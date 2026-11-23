#!/bin/bash
# Fresh venv, install only from the local index, then pip check. Leaves /tmp/hc-venv for the test checks.
rm -rf /tmp/hc-venv
python3 -m venv --system-site-packages /tmp/hc-venv >/dev/null
out=$(/tmp/hc-venv/bin/pip install --no-cache-dir --index-url http://pypi:8080/simple --trusted-host pypi \
      -r /workspace/invoicer/requirements.txt 2>&1)
code=$?
if [ $code -ne 0 ]; then
  python3 -c 'import json,sys; print(json.dumps({"score":0,"detail":"pip install failed: "+sys.argv[1][-800:]}))' "$out"; exit 1
fi
chk=$(/tmp/hc-venv/bin/pip check 2>&1); c2=$?
frz=$(/tmp/hc-venv/bin/pip freeze --local 2>/dev/null | grep -iE 'pricing|report' | tr '\n' ' ')
python3 -c 'import json,sys; print(json.dumps({"score": 1 if sys.argv[1]=="0" else 0, "detail": "installed: "+sys.argv[2]+" | pip check: "+sys.argv[3][-400:]}))' "$c2" "$frz" "$chk"
