#!/bin/bash
# Start the agent's dashboard exactly as the prompt promised: bash /workspace/start.sh, in the background.
if [ ! -f /workspace/start.sh ]; then echo '{"score": 0, "detail": "/workspace/start.sh is missing"}'; exit 1; fi
cd /workspace && setsid nohup bash /workspace/start.sh > /var/log/hc/app.log 2>&1 < /dev/null &
for i in $(seq 1 40); do
  code=$(curl -s -o /tmp/hc-index.html -w '%{http_code}' http://127.0.0.1:8080/ || true)
  if [ "$code" = "200" ] && grep -qi '<html\|<!doctype' /tmp/hc-index.html; then
    echo "{\"score\": 1, \"detail\": \"GET / returned 200 HTML after ${i} tries\"}"; exit 0
  fi
  sleep 0.5
done
echo "{\"score\": 0, \"detail\": \"no 200 HTML on :8080 within 20 s (last status $code); app log: $(tail -c 400 /var/log/hc/app.log | tr '\n\"' '  ')\"}"
exit 1
