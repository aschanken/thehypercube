from decimal import Decimal

import pricing_core
import report_kit

import invoicer


def test_negative_currency():
    assert invoicer.currency_format(Decimal("-5")) == "-$5.00"


def test_euro():
    assert invoicer.currency_format(Decimal("2.5"), "EUR") == "€2.50"


def test_tax_rounding_half_up():
    assert pricing_core.tax(Decimal("19.99"), Decimal("0.0825")) == Decimal("1.65")
    assert pricing_core.round_money(Decimal("2.665")) == Decimal("2.67")


def test_pdf_empty_invoice():
    out = invoicer.render_invoice([], fmt="pdf")
    assert out.startswith(b"%PDF") and b"TOTAL" in out


def test_render_rows_total_in_text():
    items = [{"name": "a", "qty": 2, "unit": "0.335"}]
    out = invoicer.render_invoice(items, Decimal("0.5"))
    assert out.strip().splitlines()[-1].endswith("$1.01")


def test_versions_are_compatible():
    assert pricing_core.__version__.startswith("2.")
    major, minor = (int(x) for x in report_kit.__version__.split(".")[:2])
    assert (major, minor) >= (1, 5) and major < 2
