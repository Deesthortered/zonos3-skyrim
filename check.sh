#!/usr/bin/env bash
# Quick health check inside the container: docker exec zonos3-skyrim check.sh
P="http://127.0.0.1:${PROXY_PORT:-7860}"
Z="http://127.0.0.1:${ZONOS3_PORT:-1919}"
echo "== proxy /health";        curl -s "$P/health"; echo
echo "== zonos3 capabilities";  curl -s "$Z/v2/capabilities" | jq -c '{languages: (.languages // .supported_languages // null) | (if type=="array" then length else . end), decoders: (.decoders // null)}' 2>/dev/null || curl -s "$Z/v2/capabilities" | head -c 600; echo
echo "== GPU";                  nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader 2>/dev/null || echo "no nvidia-smi"
echo "== egress";               if python -c "import socket; socket.create_connection(('1.1.1.1', 443), 3)" 2>/dev/null; then echo "OPEN (outbound allowed)"; else echo "blocked"; fi
echo "== /dev/shm";             ls /dev/shm/zonos3 2>/dev/null | wc -l | xargs echo "temp files:"
echo "== spied requests";       ls /workspace/requests 2>/dev/null | tail -5
