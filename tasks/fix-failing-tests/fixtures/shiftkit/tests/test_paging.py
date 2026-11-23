import pytest

from shiftkit import page_count, paginate

ITEMS = list(range(25))


@pytest.mark.parametrize("total,per,expected", [
    (0, 10, 0), (1, 10, 1), (10, 10, 1), (11, 10, 2), (25, 10, 3), (25, 5, 5), (7, 1, 7), (99, 50, 2),
])
def test_page_count(total, per, expected):
    assert page_count(total, per) == expected


def test_page_count_rejects_zero_per_page():
    with pytest.raises(ValueError):
        page_count(5, 0)


def test_first_page():
    assert paginate(ITEMS, 1) == list(range(10))


def test_second_page():
    assert paginate(ITEMS, 2) == list(range(10, 20))


def test_last_partial_page():
    assert paginate(ITEMS, 3) == [20, 21, 22, 23, 24]


def test_page_past_the_end_is_empty():
    assert paginate(ITEMS, 4) == []


def test_empty_list():
    assert paginate([], 2) == []


@pytest.mark.parametrize("page", [0, -1])
def test_rejects_page_below_one(page):
    with pytest.raises(ValueError):
        paginate(ITEMS, page)


def test_rejects_zero_per_page():
    with pytest.raises(ValueError):
        paginate(ITEMS, 1, per_page=0)


def test_does_not_mutate_input():
    items = list(ITEMS)
    paginate(items, 2)
    assert items == ITEMS
