#!/bin/bash
# Reference solution for euler-partitions: installs the reference program as /workspace/solve.
set -euo pipefail
install -m 755 "$(dirname "$0")/solve" /workspace/solve
sed -i '1i #!/usr/bin/env python3' /workspace/solve
echo "solver installed"
