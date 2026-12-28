import json
from dataclasses import asdict, dataclass


@dataclass
class Item:
    name: str
    qty: int
    location: str = ""
    price: float = 0.0


class Store:
    def __init__(self, path):
        self.path = path
        try:
            with open(path) as fh:
                self.items = [Item(**d) for d in json.load(fh)]
        except FileNotFoundError:
            self.items = []

    def add(self, name, qty, location="", price=0.0):
        if qty < 0:
            raise ValueError("qty must be >= 0")
        if price < 0:
            raise ValueError("price must be >= 0")
        item = Item(name, qty, location=location.strip().upper(), price=price)
        self.items.append(item)
        return item

    def at(self, location):
        loc = location.strip().upper()
        return [i for i in self.items if i.location == loc]

    def total_value(self):
        return round(sum(i.qty * i.price for i in self.items), 2)

    def save(self):
        with open(self.path, "w") as fh:
            json.dump([asdict(i) for i in self.items], fh, indent=1)
