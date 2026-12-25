#!/usr/bin/env bash
# Voice a list of real game lines, each plain and with emotion controls:
#   docker exec zonos3-skyrim bash /workspace/lines.sh /workspace/lines/intimate.jsonl
# Input: one JSON object per line {"id","voice","text","controls":{...}}.
# Output: /workspace/out/lines/<file>/<id>-<voice>-x<scale>.wav, one per SCALES
# entry (default "0 0.3 0.6"): the controls multiplied by it, x0 = no emotion.
# CONCAT=1 adds scene-x<scale>.wav with all lines in order (GAP seconds between, default 0.5).
# The text files stay in workspace (not in git): they are the user's game dialogue.
set -uo pipefail
IN=${1:?usage: lines.sh <file.jsonl>}
P="http://127.0.0.1:${PROXY_PORT:-7860}"
OUT="/workspace/out/lines/$(basename "$IN" .jsonl)"
SEEDS=${SEEDS:-${SEED:-42}}   # several seeds: SEEDS="1 2 3", file names get -s<seed>
SCALES=${SCALES:-"0 0.3 0.6"}
mkdir -p "$OUT"
while IFS= read -r row; do
    [ -z "$row" ] && continue
    id=$(jq -r .id <<<"$row"); v=$(jq -r .voice <<<"$row")
    for seed in $SEEDS; do
    for k in $SCALES; do
        kind="x$k"
        ctl=$(jq -c --argjson k "$k" '(.controls // {}) | with_entries(.value = (.value * $k * 100 | round / 100)) | with_entries(select(.value != 0))' <<<"$row")
        body=$(jq -c --argjson c "$ctl" --argjson seed "$seed" --arg interj "${INTERJ:-on}" \
            '{model:"zonos3", input:.text, voice:.voice, x_stress:"off", x_interj:$interj, seed:$seed, response_format:"wav"} + (if $c == {} then {} else {controls:$c} end)' <<<"$row")
        f="$OUT/$id-$v-$kind$([ "$SEEDS" != "$seed" ] && echo "-s$seed").wav"
        t0=$(date +%s.%N)
        code=$(curl -s -o "$f" -w '%{http_code}' -H 'Content-Type: application/json' -d "$body" "$P/v1/audio/speech")
        el=$(echo "$(date +%s.%N) - $t0" | bc)
        if [ "$code" != 200 ]; then echo "  $id $v $kind: HTTP $code $(head -c 300 "$f")"; rm -f "$f"; continue; fi
        dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f")
        printf '  %s %-16s %-5s %5.1f s audio in %5.2f s  %s\n' "$id" "$v" "$kind s$seed" "$dur" "$el" "$([ "$ctl" != "{}" ] && echo "$ctl")"
    done
    done
done < "$IN"
# CONCAT=1: also glue the lines of each scale (first seed) into one scene-x<scale>.wav
if [ "${CONCAT:-0}" = 1 ]; then
    seed=${SEEDS%% *}
    for k in $SCALES; do
        lst="$OUT/.concat-x$k.txt"; : > "$lst"; first=""
        while IFS= read -r row; do
            [ -z "$row" ] && continue
            id=$(jq -r .id <<<"$row"); v=$(jq -r .voice <<<"$row")
            f="$OUT/$id-$v-x$k$([ "$SEEDS" != "$seed" ] && echo "-s$seed").wav"
            [ -f "$f" ] || continue
            if [ -z "$first" ]; then
                first=$f; sr=$(ffprobe -v error -select_streams a:0 -show_entries stream=sample_rate -of csv=p=0 "$f")
                ffmpeg -nostdin -v error -y -f lavfi -i "anullsrc=r=$sr:cl=mono" -t "${GAP:-0.5}" -c:a pcm_s16le "$OUT/.gap.wav"
            fi
            printf "file '%s'\nfile '%s'\n" "$f" "$OUT/.gap.wav" >> "$lst"
        done < "$IN"
        if [ -n "$first" ]; then
            ffmpeg -nostdin -v error -y -f concat -safe 0 -i "$lst" -ar "$sr" -ac 1 -c:a pcm_s16le "$OUT/scene-x$k.wav" \
                && echo "scene: $OUT/scene-x$k.wav ($(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT/scene-x$k.wav") s)"
        fi
        rm -f "$lst"
    done
    rm -f "$OUT/.gap.wav"
fi
echo "files: $OUT (= workspace\\out\\lines\\$(basename "$IN" .jsonl))"
