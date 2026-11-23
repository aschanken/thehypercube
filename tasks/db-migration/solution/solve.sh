#!/bin/bash
# Reference: rebuild users and orders in one SQL migration, then point the report queries at the new columns.
set -euo pipefail
D="$(dirname "$0")/files"
cd /workspace/shop
cp "$D/004_split_name_fk.sql" migrations/
cp "$D/report.py" shop/report.py
python3 migrate.py shop.db
python3 -m pytest -q -p no:cacheprovider tests
