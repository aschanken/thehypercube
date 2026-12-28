from decimal import Decimal

import invoicer

ITEMS = [{"name": "widget", "qty": 3, "unit": "1.555"}, {"name": "gadget", "qty": 1, "unit": "10.00"}]


def test_line_total_rounds_half_up():
    assert invoicer.line_total(3, "1.555") == Decimal("4.67")


def test_currency_format():
    assert invoicer.currency_format(Decimal("1234.5")) == "$1,234.50"


def test_total_with_tax():
    assert invoicer.invoice_total(ITEMS, Decimal("0.10")) == Decimal("16.14")


def test_render_text():
    out = invoicer.render_invoice(ITEMS)
    assert out.splitlines()[0] == "item | qty | unit | total"
    assert "TOTAL" in out


def test_render_pdf():
    out = invoicer.render_invoice(ITEMS, fmt="pdf")
    assert isinstance(out, bytes) and out.startswith(b"%PDF")
