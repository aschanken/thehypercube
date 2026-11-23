"""requirements.txt pins every dependency exactly."""
import json, re
lines = [l.split("#")[0].strip() for l in open("/workspace/invoicer/requirements.txt") if l.split("#")[0].strip()]
loose = [l for l in lines if not re.fullmatch(r"[A-Za-z0-9_.\-\[\]]+==[0-9][0-9A-Za-z.\-+]*", l)]
print(json.dumps({"score": 0 if loose or not lines else 1, "detail": f"unpinned: {loose}" if loose else f"{len(lines)} pins"}))
