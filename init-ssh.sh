#!/usr/bin/env bash
# SSH setup. Runs once before any model server starts.
set -euo pipefail

log() { echo "[ssh] $*"; }

# Host keys are generated at runtime, never baked into the image: it is public,
# and shipped host private keys would let anyone impersonate this pod.
# Stored on the volume so the fingerprint survives Stop/Start.
HOSTKEYS=/workspace/.sshd_hostkeys

if mkdir -p "$HOSTKEYS" 2>/dev/null; then
    chmod 700 "$HOSTKEYS" 2>/dev/null || true
    if compgen -G "$HOSTKEYS/ssh_host_*" >/dev/null; then
        cp "$HOSTKEYS"/ssh_host_* /etc/ssh/
        log "host keys restored from volume"
    else
        ssh-keygen -A
        cp /etc/ssh/ssh_host_* "$HOSTKEYS"/
        log "host keys generated and saved to volume"
    fi
else
    ssh-keygen -A
    log "volume not writable, host keys are per-run only"
fi

# Permissions must be fixed after every copy, not preserved by it. A RunPod
# network volume does not carry Unix modes: files land there as 0666, and
# "cp -a" faithfully restores 0666 into /etc/ssh, after which sshd refuses to
# use the keys and dies with "no hostkeys available -- exiting".
chmod 600 /etc/ssh/ssh_host_*_key
chmod 644 /etc/ssh/ssh_host_*_key.pub

# PUBLIC_KEY is the RunPod convention: filled from the Connect tab.
mkdir -p /root/.ssh
chmod 700 /root/.ssh

if [ -n "${PUBLIC_KEY:-}" ]; then
    touch /root/.ssh/authorized_keys
    echo "$PUBLIC_KEY" >> /root/.ssh/authorized_keys
    sort -u /root/.ssh/authorized_keys -o /root/.ssh/authorized_keys
    chmod 600 /root/.ssh/authorized_keys
    log "authorized_keys updated from PUBLIC_KEY"
else
    log "WARNING: PUBLIC_KEY not set, key login unavailable"
fi

mkdir -p /run/sshd
/usr/sbin/sshd
log "sshd listening on 22"
