#!/bin/bash
# Reference solution for sys-dashboard: a stdlib Python server that samples /proc once a second,
# and one self-contained page that draws its charts on canvas.
set -euo pipefail
mkdir -p /workspace/dashboard
cp "$(dirname "$0")/app/server.py" "$(dirname "$0")/app/index.html" /workspace/dashboard/
cat > /workspace/start.sh <<'EOS'
#!/bin/bash
cd /workspace/dashboard && exec python3 server.py
EOS
chmod +x /workspace/start.sh
echo "dashboard installed"
