#!/bin/bash
# Reference: report-kit 1.5 is the only release that supports pricing-core 2.x and still renders PDF.
# It renamed render(fmt=) to render(format=), so the one call site changes too.
set -euo pipefail
cd /workspace/invoicer
cat > requirements.txt <<'REQ'
pricing-core==2.1.0
report-kit==1.5.0
REQ
sed -i 's/return render(invoice_rows(items, tax_rate, currency), fmt=fmt)/return render(invoice_rows(items, tax_rate, currency), format=fmt)/' invoicer/__init__.py
grep -q 'format=fmt' invoicer/__init__.py
pip install -q -r requirements.txt
python3 -m pytest -q tests
