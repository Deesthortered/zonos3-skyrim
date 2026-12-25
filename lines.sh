#!/usr/bin/env bash
# Voice a list of real game lines, each plain and with emotion controls:
#   docker exec zonos3-skyrim bash /workspace/lines.sh /workspace/lines/intimate.jsonl
# Input: one JSON object per line {"id","voice","text","controls":{...}}.
# Output: /workspace/out/lines/<file>/<id>-<voice>-x<scale>.wav, one per SCALES
# entry (default "0 0.3 0.6"): the controls multiplied by it, x0 = no emotion.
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
echo "files: $OUT (= workspace\\out\\lines\\$(basename "$IN" .jsonl))"
