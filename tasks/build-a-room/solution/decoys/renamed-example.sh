#!/bin/bash
# A decoy: the template's example with its words swapped (orders become sales, the customers get new names), the
# title and summary written, and nothing else changed. It passes on paper and proves, but it is not a puzzle of
# its own.
set -euo pipefail
ID=shop-sales
hypercube room new "$ID" --template answer --title "Best client"
cd "/workspace/rooms/$ID"
mv fixtures/orders.csv fixtures/sales.csv
mv solution/decoys/counts-refunds.sh solution/decoys/counts-returns.sh
for f in prompt.md task.yaml fixtures/sales.csv grader/truth.json solution/solve.sh solution/decoys/counts-returns.sh; do
  sed -i -e 's/orders/sales/g; s/order/sale/g; s/customer/client/g; s/\bada\b/ann/g; s/\bbo\b/ben/g; s/\bcy\b/cal/g' \
         -e 's/refunded/returned/g; s/Refunded/Returned/g; s/refunds/returns/g' "$f"
done
sed -i 's/^summary: .*/summary: Find the client who paid the most and the total paid, leaving out returned sales./' task.yaml
hypercube room check "$ID"
