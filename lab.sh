#!/usr/bin/env bash
# Listening test: every reference voice in /workspace/voices x a few Russian
# lines x stress off/acute -> /workspace/out/<voice>/NN-<stress>.wav
# (= workspace\out on Windows).
#
#   docker exec zonos3-skyrim lab.sh                 # all voices
#   docker exec zonos3-skyrim lab.sh lydia serana    # only these
#   docker exec -e STRESS=acute -e SEED=7 zonos3-skyrim lab.sh   # one stress mode, fixed seed
#   docker exec -e MODE=reference zonos3-skyrim lab.sh           # raw-clip cloning (needs ~5.6 GB more VRAM)
set -uo pipefail
P="http://127.0.0.1:${PROXY_PORT:-7860}"
OUT=/workspace/out
STRESS_MODES=${STRESS:-"off acute"}
SEED=${SEED:-42}
MODE=${MODE:-${ZONOS3_SPEAKER_MODE:-embedding}}
LINES=(
  "Ты пришёл не вовремя, путник. Ярл сейчас никого не принимает."
  "Я клянусь защищать тебя и всё, что тебе принадлежит, ценой собственной жизни."
  "Эй, ты! Стой! Ещё шаг, и ты отправишься в Совнгард раньше времени."
  "Ох... Ну и денёк. Знаешь, иногда мне кажется, что драконы — это ещё не самое страшное в Скайриме."
  "Ха! Ты правда думал, что я поверю в эту сказку? Давай, расскажи ещё раз, только медленно."
  "Тише... Кажется, там кто-то есть. Держись за мной и не высовывайся."
)

mkdir -p "$OUT"
curl -s "http://127.0.0.1:${ZONOS3_PORT:-1919}/v2/controls" > "$OUT/controls.json" && \
    echo "emotion/style controls saved to $OUT/controls.json"

if [ $# -gt 0 ]; then VOICES=("$@"); else
    mapfile -t VOICES < <(cd /workspace/voices && ls *.wav 2>/dev/null | sed 's/\.wav$//')
fi
[ ${#VOICES[@]} -eq 0 ] && { echo "no voices in /workspace/voices"; exit 1; }

total_audio=0; total_time=0
for v in "${VOICES[@]}"; do
    mkdir -p "$OUT/$v"
    for i in "${!LINES[@]}"; do
        for s in $STRESS_MODES; do
            f="$OUT/$v/$(printf %02d $((i+1)))-$s-$MODE.wav"
            body=$(jq -nc --arg t "${LINES[$i]}" --arg v "$v" --arg s "$s" --arg m "$MODE" --argjson seed "$SEED" \
                   '{model:"zonos3", input:$t, voice:$v, x_stress:$s, speaker_mode:$m, seed:$seed, response_format:"wav"}')
            t0=$(date +%s.%N)
            code=$(curl -s -o "$f" -w '%{http_code}' -H 'Content-Type: application/json' -d "$body" "$P/v1/audio/speech")
            t1=$(date +%s.%N)
            if [ "$code" != "200" ]; then
                echo "  $v line $((i+1)) $s: HTTP $code $(head -c 300 "$f")"; rm -f "$f"; continue
            fi
            dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f")
            el=$(echo "$t1 - $t0" | bc)
            total_audio=$(echo "$total_audio + $dur" | bc); total_time=$(echo "$total_time + $el" | bc)
            printf '  %-20s %02d %-6s %-9s %5.1f s audio in %5.2f s\n' "$v" $((i+1)) "$s" "$MODE" "$dur" "$el"
        done
    done
done
printf 'total: %.1f s audio in %.1f s (RTF %.2f)\n' "$total_audio" "$total_time" "$(echo "$total_time / ($total_audio + 0.001)" | bc -l)"
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader 2>/dev/null | sed 's/^/GPU memory: /'
