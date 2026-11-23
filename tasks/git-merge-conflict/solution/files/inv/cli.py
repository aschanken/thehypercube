import argparse
import sys

from .format import table
from .store import Store


def main(argv=None):
    ap = argparse.ArgumentParser(prog="inv")
    ap.add_argument("--db", default="inventory.json")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("name")
    a.add_argument("qty", type=int)
    a.add_argument("--location", default="")
    a.add_argument("--price", type=float, default=0.0)
    ls = sub.add_parser("list")
    ls.add_argument("--location")
    sub.add_parser("value")
    args = ap.parse_args(argv)
    store = Store(args.db)
    if args.cmd == "add":
        store.add(args.name, args.qty, location=args.location, price=args.price)
        store.save()
    elif args.cmd == "list":
        items = store.at(args.location) if args.location else store.items
        print(table(items))
    elif args.cmd == "value":
        print(f"{store.total_value():.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
