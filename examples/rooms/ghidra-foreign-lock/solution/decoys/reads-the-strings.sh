#!/bin/bash
# A decoy: takes what a plain look at the file's text gives, and treats the answer as a common checksum of the serial.
cat > /workspace/respond.py <<'PY'
import sys, zlib
print(f"{zlib.crc32(sys.argv[1].encode()):08X}")
PY
echo '{"door_code": "HATCH OPEN", "service_word": "SERVICE MODE"}' > /workspace/answer.json
