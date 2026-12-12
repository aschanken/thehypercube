#!/bin/bash
# The reference: reads the firmware with Ghidra, as a subject must, and works the three answers out of what Ghidra
# says. Nothing here knows the door code, the service word or any answer.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d /tmp/lock-XXXXXX)"
mkdir -p "$work/project" "$work/scripts" "$work/out"
cp "$here/DumpLock.java" "$work/scripts/"
"${GHIDRA_INSTALL_DIR:-/opt/needs/ghidra}/support/analyzeHeadless" "$work/project" lock -import /workspace/lock.elf \
    -scriptPath "$work/scripts" -postScript DumpLock.java "$work/out" > "$work/ghidra.log" 2>&1 \
    || { tail -n 40 "$work/ghidra.log"; exit 1; }
test -s "$work/out/decompiled.c" || { tail -n 40 "$work/ghidra.log"; echo "Ghidra wrote no decompiled code"; exit 1; }
python3 "$here/solve.py" "$work/out"
