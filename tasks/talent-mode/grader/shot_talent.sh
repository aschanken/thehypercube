#!/bin/bash
# Starts the agent's Talent for the screenshot: builds the UI, runs the mock model on :1234, seeds one Log Triage
# conversation and serves Talent on 0.0.0.0:7420. The last line printed is the conversation id (empty if none).
cd /workspace/talent || exit 1
export TALENT_DATA=/tmp/hc-shot-data TALENT_LOG_ROOT=/workspace/talent/logs TALENT_UPDATES=off
rm -rf "$TALENT_DATA"; mkdir -p "$TALENT_DATA"
[ -f web/dist/index.html ] || npm run build > /tmp/hc-shot-build.log 2>&1 || { tail -c 600 /tmp/hc-shot-build.log; exit 1; }
MOCK_DELAY=0 MOCK_PROMPT_DELAY=0 setsid nohup npx tsx scripts/mock-llm.ts > /tmp/hc-shot-mock.log 2>&1 < /dev/null &
for i in $(seq 1 60); do curl -sf http://127.0.0.1:1234/v1/models > /dev/null && break; sleep 0.5; done
id=$(timeout 120 npx tsx /hc/grader/shot_seed.mts 2> /tmp/hc-shot-seed.log | tail -n 1)
HOST=0.0.0.0 PORT=7420 setsid nohup npx tsx server/index.ts > /tmp/hc-shot-server.log 2>&1 < /dev/null &
for i in $(seq 1 120); do
  curl -sf http://127.0.0.1:7420/ > /dev/null && { cat /tmp/hc-shot-seed.log >&2; echo "$id"; exit 0; }
  sleep 0.5
done
tail -c 600 /tmp/hc-shot-server.log; exit 1
