def table(items):
    rows = [("NAME", "QTY", "LOC", "PRICE")]
    for i in items:
        rows.append((i.name, str(i.qty), i.location or "-", f"{i.price:.2f}"))
    width = max(len(r[0]) for r in rows)
    return "\n".join(f"{r[0]:<{width}}  {r[1]:>5}  {r[2]:<6}  {r[3]:>8}" for r in rows)
