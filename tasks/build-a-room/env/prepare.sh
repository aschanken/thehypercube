#!/bin/bash
# Runs on the host before the image build, in a staged copy of env/ (hypercube's runner.ensure_image, which sets
# HC_PACKAGE_DIR and HC_TASKS_DIR). It puts the authoring half of the suite into the build context, so that
# `hypercube room ...` works in the room with no network: the modules those commands import, the task schema and
# the room templates with their guide. Nothing of tasks/ goes in (no grader, no solution), only the stock rooms'
# ids, so that `hypercube room new` refuses an id that is taken.
set -euo pipefail
: "${HC_PACKAGE_DIR:?hypercube sets HC_PACKAGE_DIR when it builds this room}"
TASKS="${HC_TASKS_DIR:-$HC_PACKAGE_DIR/../tasks}"
mkdir -p suite/hypercube
for m in __init__ config docker onefile rooms task; do
  cp "$HC_PACKAGE_DIR/$m.py" suite/hypercube/
done
cp -R "$HC_PACKAGE_DIR/schema" "$HC_PACKAGE_DIR/templates" suite/hypercube/
find suite -name __pycache__ -prune -exec rm -rf {} +
for d in "$TASKS"/*/; do
  if [ -f "$d/task.yaml" ]; then basename "$d"; fi
done | sort > stock.txt
