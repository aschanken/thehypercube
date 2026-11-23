ARG HC_BASE
FROM ${HC_BASE}
# Start state: /workspace/shop with shop.db at schema v3 (20,000 users, 30,000 orders, 40 orphaned orders).
COPY shop/ /workspace/shop/
RUN cd /workspace/shop && python3 make_v3_db.py shop.db && python3 -c "import sqlite3; print(sqlite3.connect('shop.db').execute('pragma user_version').fetchone())"
