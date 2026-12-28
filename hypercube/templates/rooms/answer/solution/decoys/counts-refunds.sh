#!/bin/bash
# A decoy: a believable wrong answer the room must catch. It forgets the rule that refunded orders do not count.
set -euo pipefail
python3 - <<'PY'
import csv, json
from decimal import Decimal

spent = {}
with open("/workspace/orders.csv") as f:
    for row in csv.DictReader(f):
        spent[row["customer"]] = spent.get(row["customer"], Decimal(0)) + Decimal(row["amount"])
answer = {"top_customer": max(spent, key=spent.get), "paid_total": f"{sum(spent.values()):.2f}"}
with open("/workspace/answer.json", "w") as f:
    json.dump(answer, f)
PY
