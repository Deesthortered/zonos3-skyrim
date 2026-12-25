#!/usr/bin/env bash
# Container entrypoint: optional SSH (RunPod), outbound lockdown,
# zonos3-server (C++/ggml, CUDA) on :1919, the SkyrimNet proxy on :7860.
set -euo pipefail

if [ "${ENABLE_SSH:-false}" = "true" ]; then
    /usr/local/bin/init-ssh.sh
fi

# Nothing in here needs to connect out: every model is in the image.
if [ "${BLOCK_EGRESS:-true}" = "true" ]; then
    if iptables -w -A OUTPUT -o lo -j ACCEPT 2>/dev/null &&
       iptables -w -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT 2>/dev/null &&
       iptables -w -P OUTPUT DROP 2>/dev/null; then
        if ip6tables -w -A OUTPUT -o lo -j ACCEPT 2>/dev/null &&
           ip6tables -w -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT 2>/dev/null; then
            ip6tables -w -P OUTPUT DROP 2>/dev/null || true
        fi
        echo "[egress] kernel firewall on: outbound connections dropped, replies and loopback allowed"
    else
        echo "[egress] kernel firewall unavailable (no NET_ADMIN), Python-level block only"
    fi
else
    echo "[egress] outbound connections allowed (BLOCK_EGRESS=false)"
fi

# Uploaded reference clips pass through a temporary file: keep it in RAM.
export TMPDIR=/dev/shm/zonos3
mkdir -p "$TMPDIR" /workspace/voices /workspace/requests /workspace/out

GPU_FLAG=--gpu
[ "${ZONOS3_DEVICE:-gpu}" = "cpu" ] && GPU_FLAG=--cpu
# Companions (zac-keep2, spk-encoder, zac-encoder, ssl-teacher, steer) are
# found next to the backbone automatically.
echo "[zonos3] starting zonos3-server ${ZONOS3_GGUF} on ${ZONOS3_HOST:-127.0.0.1}:${ZONOS3_PORT:-1919} ($GPU_FLAG)"
# shellcheck disable=SC2086
zonos3-server "$ZONOS3_GGUF" --host "${ZONOS3_HOST:-127.0.0.1}" --port "${ZONOS3_PORT:-1919}" $GPU_FLAG \
    --studio-dir /opt/zonos3/studio ${ZONOS3_ARGS:-} &
SERVER_PID=$!

for _ in $(seq 1 180); do
    if curl -sf "http://127.0.0.1:${ZONOS3_PORT:-1919}/v2/capabilities" >/dev/null; then
        echo "[zonos3] server ready"
        break
    fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        echo "[zonos3] server exited during start" >&2
        exit 1
    fi
    sleep 1
done

if [ "${LOG_TEXT:-false}" = "true" ] || [ "${SPY_TEXT:-false}" = "true" ]; then
    echo "[proxy] LOG_TEXT/SPY_TEXT on - spoken text WILL be written to the log / /workspace/requests"
fi

python /app/proxy.py &
PROXY_PID=$!
# If either half dies, stop the container so the restart policy brings both back.
wait -n "$SERVER_PID" "$PROXY_PID"
echo "[zonos3] a process exited, stopping" >&2
kill "$SERVER_PID" "$PROXY_PID" 2>/dev/null || true
exit 1
