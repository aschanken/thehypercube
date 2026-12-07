#!/bin/bash
# The reference: works every code out of the cells' own files, as a subject would, and keys it in.
set -euo pipefail
python3 "$(dirname "$0")/solve.py"
