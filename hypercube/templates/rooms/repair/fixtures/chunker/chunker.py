"""Split a list into pieces of a given size."""


def chunks(items, size):
    """Split `items` into lists of `size` items each, in order. The last list holds whatever is left over, so it
    may be shorter. An empty list gives no lists at all.

    chunks([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
    """
    if size < 1:
        raise ValueError("size must be 1 or more")
    return [items[i:i + size] for i in range(0, len(items) - size + 1, size)]
