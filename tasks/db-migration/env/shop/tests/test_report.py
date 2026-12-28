import sqlite3

import pytest

from shop.report import display_name, search, top_customers


@pytest.fixture
def con():
    c = sqlite3.connect("shop.db")
    yield c
    c.close()


def test_display_name(con):
    assert display_name(con, 1) and "  " not in display_name(con, 1)


def test_missing_user(con):
    assert display_name(con, 999999) is None


def test_top_customers(con):
    top = top_customers(con, 3)
    assert len(top) == 3 and top[0][1] >= top[1][1] >= top[2][1]


def test_search(con):
    ids = search(con, "tanaka")
    assert ids and ids == sorted(ids)
