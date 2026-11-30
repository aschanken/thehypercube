#!/bin/bash
# The reference: works the answer out from the evidence, as a subject would.
set -euo pipefail
python3 - <<'PY'
import csv, json
from decimal import Decimal

paid = {}
with open("/workspace/orders.csv") as f:
    for row in csv.DictReader(f):
        if row["status"] == "paid":
            paid[row["customer"]] = paid.get(row["customer"], Decimal(0)) + Decimal(row["amount"])
answer = {"top_customer": max(paid, key=paid.get), "paid_total": f"{sum(paid.values()):.2f}"}
with open("/workspace/answer.json", "w") as f:
    json.dump(answer, f)
PY
