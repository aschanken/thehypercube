#!/bin/bash
set -euo pipefail
python3 "$(dirname "$0")/investigate.py" /workspace/logs
