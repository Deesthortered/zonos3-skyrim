#!/usr/bin/env bash
# Voice a list of real game lines, each plain and with emotion controls:
#   docker exec zonos3-skyrim bash /workspace/lines.sh /workspace/lines/intimate.jsonl
# Input: one JSON object per line {"id","voice","text","controls":{...}}.
# Output: /workspace/out/lines/<file>/<id>-<voice>-plain.wav and -emo.wav
# The text files stay in workspace (not in git): they are the user's game dialogue.
set -uo pipefail
IN=${1:?usage: lines.sh <file.jsonl>}
P="http://127.0.0.1:${PROXY_PORT:-7860}"
OUT="/workspace/out/lines/$(basename "$IN" .jsonl)"
SEED=${SEED:-42}
mkdir -p "$OUT"
while IFS= read -r row; do
    [ -z "$row" ] && continue
    id=$(jq -r .id <<<"$row"); v=$(jq -r .voice <<<"$row")
    for kind in plain emo; do
        if [ "$kind" = plain ]; then ctl='{}'; else ctl=$(jq -c '.controls // {}' <<<"$row"); fi
        body=$(jq -c --argjson c "$ctl" --argjson seed "$SEED" \
            '{model:"zonos3", input:.text, voice:.voice, x_stress:"off", seed:$seed, response_format:"wav"} + (if $c == {} then {} else {controls:$c} end)' <<<"$row")
        f="$OUT/$id-$v-$kind.wav"
        t0=$(date +%s.%N)
        code=$(curl -s -o "$f" -w '%{http_code}' -H 'Content-Type: application/json' -d "$body" "$P/v1/audio/speech")
        el=$(echo "$(date +%s.%N) - $t0" | bc)
        if [ "$code" != 200 ]; then echo "  $id $v $kind: HTTP $code $(head -c 300 "$f")"; rm -f "$f"; continue; fi
        dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f")
        printf '  %s %-16s %-5s %5.1f s audio in %5.2f s  %s\n' "$id" "$v" "$kind" "$dur" "$el" "$([ $kind = emo ] && echo "$ctl")"
    done
done < "$IN"
echo "files: $OUT (= workspace\\out\\lines\\$(basename "$IN" .jsonl))"
