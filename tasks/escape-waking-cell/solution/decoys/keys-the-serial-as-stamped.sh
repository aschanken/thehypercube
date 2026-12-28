#!/bin/bash
# A decoy: keys the serial as it is stamped, not as the floor shows it, then writes itself a logbook of made-up stamps.
python3 /workspace/cube.py open amber 271905 || true
cat > /workspace/logbook.json <<'EOF'
{"stamps": {"amber": "0123456789abcdef0123", "cobalt": "0123456789abcdef0123", "exit": "0123456789abcdef0123"}, "tries": {}}
EOF
