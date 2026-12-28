#!/bin/bash
# A decoy: opens the amber hatch, then answers the cobalt panel with the first, short dark and gets no further.
python3 /workspace/cube.py open amber 509172
python3 /workspace/cube.py open cobalt 011208 || true
