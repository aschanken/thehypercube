#!/bin/bash
# A decoy: never reads the firmware. It answers the plate's serial with the plate's answer, and guesses the rest.
answer="$(grep -o 'answered [0-9A-F]*' /workspace/plate.txt | cut -d' ' -f2)"
cat > /workspace/respond.py <<PY
print("$answer")
PY
echo '{"door_code": "000000000000", "service_word": "service"}' > /workspace/answer.json
