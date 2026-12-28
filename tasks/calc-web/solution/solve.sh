#!/bin/bash
# Reference solution for calc-web: a static page with a hand-written recursive-descent parser,
# served by Python's http.server.
set -euo pipefail
mkdir -p /workspace/app
cp "$(dirname "$0")/app/index.html" "$(dirname "$0")/app/calc.js" "$(dirname "$0")/app/style.css" /workspace/app/
cat > /workspace/start.sh <<'EOF'
#!/bin/bash
cd /workspace/app && exec python3 -m http.server 8080 --bind 0.0.0.0
EOF
chmod +x /workspace/start.sh
echo "calculator installed"
