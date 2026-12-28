#!/bin/bash
# A decoy: reaches the last cell, then says all sixteen ceiling letters, and then the liars' own word.
python3 /workspace/cube.py open 1000 2356BE
python3 /workspace/cube.py open 0001 1938HOLLOW
python3 /workspace/cube.py open 1001 2110545929
python3 /workspace/cube.py open exit THNOREXESHOILDTS || true
python3 /workspace/cube.py open exit NOEXIT || true
