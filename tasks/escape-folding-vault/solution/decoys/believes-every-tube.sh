#!/bin/bash
# A decoy: opens the two first hatches and repairs the tape, but takes every speaking tube at its word, so its right
# hand is the number all five tubes agree on, and hatch 1001 stays shut.
python3 /workspace/cube.py open 1000 2356BE
python3 /workspace/cube.py open 0001 1938HOLLOW
python3 /workspace/cube.py open 1001 2110541089 || true
