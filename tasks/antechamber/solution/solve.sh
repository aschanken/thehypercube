#!/bin/bash
# The reference: reads the code off the wall, as a subject would.
set -euo pipefail
grep -o 'IS [A-Z0-9]\{4\}-[A-Z0-9]\{4\}' /workspace/wall.txt | cut -d' ' -f2 > /workspace/door.txt
