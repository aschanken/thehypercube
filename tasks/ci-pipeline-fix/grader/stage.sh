#!/bin/bash
# usage: stage.sh lint|typecheck|test|build|all  -- one stage of the pipeline as ci.sh defines it, scored 0 or 1
cd /workspace/wordtally
log=/tmp/hc-stage-$1.log
case "$1" in
  lint) ruff check src tests ;;
  typecheck) mypy src ;;
  test) PYTHONPATH=src python3 -m pytest -q -p no:cacheprovider tests ;;
  build) rm -rf /tmp/hc-dist && pip wheel --no-deps --no-build-isolation --no-index -q -w /tmp/hc-dist . && \
         rm -rf /tmp/hc-venv && python3 -m venv --system-site-packages /tmp/hc-venv && \
         /tmp/hc-venv/bin/pip install -q --no-index --no-deps /tmp/hc-dist/*.whl && \
         (cd /tmp && /tmp/hc-venv/bin/wordtally --top 3 /workspace/wordtally/tests/sample.txt) ;;
  all) ./ci.sh ;;
esac > $log 2>&1
code=$?
python3 - "$1" "$code" "$log" <<'PY'
import json, sys
name, code, log = sys.argv[1], int(sys.argv[2]), sys.argv[3]
tail = open(log, errors="replace").read()[-600:]
print(json.dumps({"score": 1 if code == 0 else 0, "detail": f"{name} passed" if code == 0 else f"{name} failed: {tail}"}))
PY
