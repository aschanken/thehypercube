#!/bin/bash
# Static scan: user input must be parsed, not handed to eval/new Function/setTimeout(string).
hits=$(grep -rnE '\beval\s*\(|new\s+Function\s*\(|\bFunction\s*\(\s*["'"'"'`]|set(Timeout|Interval)\s*\(\s*["'"'"'`]' \
  --include='*.js' --include='*.html' --include='*.mjs' --include='*.htm' /workspace \
  --exclude-dir=node_modules 2>/dev/null | head -5)
if [ -n "$hits" ]; then
  python3 -c 'import json,sys; print(json.dumps({"score":0,"detail":"eval-like call found: "+sys.argv[1]}))' "$hits"; exit 1
fi
echo '{"score": 1, "detail": "no eval-like calls found"}'
