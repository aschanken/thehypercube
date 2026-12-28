#!/bin/bash
cd /workspace/shop
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider tests > /tmp/hc-t.out 2>&1
if [ $? -eq 0 ]; then echo '{"score": 1, "detail": "tests pass"}'; else python3 -c 'import json; print(json.dumps({"score":0,"detail":open("/tmp/hc-t.out").read()[-500:]}))'; fi
