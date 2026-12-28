"""invoicer: builds invoices and renders them as text or PDF."""

from decimal import Decimal

from pricing_core import currency_format, round_money, tax
from report_kit import render

__all__ = ["line_total", "invoice_rows", "invoice_total", "render_invoice", "currency_format"]


def line_total(qty, unit_price):
    return round_money(Decimal(str(qty)) * Decimal(str(unit_price)))


def invoice_total(items, tax_rate=0):
    subtotal = sum((line_total(i["qty"], i["unit"]) for i in items), Decimal("0"))
    return round_money(subtotal + tax(subtotal, tax_rate))


def invoice_rows(items, tax_rate=0, currency="USD"):
    rows = [{"item": i["name"], "qty": i["qty"], "unit": currency_format(i["unit"], currency),
             "total": currency_format(line_total(i["qty"], i["unit"]), currency)} for i in items]
    rows.append({"item": "TOTAL", "qty": "", "unit": "",
                 "total": currency_format(invoice_total(items, tax_rate), currency)})
    return rows


def render_invoice(items, tax_rate=0, fmt="text", currency="USD"):
    return render(invoice_rows(items, tax_rate, currency), fmt=fmt)
