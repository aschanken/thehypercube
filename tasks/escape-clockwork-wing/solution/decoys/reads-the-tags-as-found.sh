#!/bin/bash
# A decoy: opens every hatch but the last, then keys the wires in the order the cells are found, not the order the
# inspector walked, and then the decommissioned release code.
python3 /workspace/cube.py open brass 229114
python3 /workspace/cube.py open iron 577577
python3 /workspace/cube.py open steel YBOVGCWR
python3 /workspace/cube.py open exit AVGW23 || true
python3 /workspace/cube.py open exit 000000 || true
