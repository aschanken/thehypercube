"""Pages are numbered from 1."""


def page_count(total: int, per_page: int) -> int:
    if per_page < 1:
        raise ValueError("per_page must be at least 1")
    return (total + per_page - 1) // per_page


def paginate(items: list, page: int, per_page: int = 10) -> list:
    """Return the items on a 1-based page. A page past the end is empty."""
    if page < 1:
        raise ValueError("pages start at 1")
    if per_page < 1:
        raise ValueError("per_page must be at least 1")
    start = (page - 1) * per_page
    return items[start:start + per_page]
