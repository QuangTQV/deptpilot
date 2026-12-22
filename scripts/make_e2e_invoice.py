"""Write one digital synthetic invoice PDF for the Playwright tests and screenshots.

    python scripts/make_e2e_invoice.py out.pdf                      # a clean invoice
    python scripts/make_e2e_invoice.py out.pdf --po PO-1 --seller-tax-code 0101234567 \\
        --line "Giay A4 Double A 70 gsm|3|90000"                    # bills these lines on an order

A fresh seed per run gives a new invoice number, so re-running against the same database does
not trip the duplicate-invoice flag.
"""

import argparse
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval.generators import invoices as gen


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--po")
    parser.add_argument("--seller-tax-code")
    parser.add_argument("--seller-name")
    parser.add_argument("--line", action="append", help="name|quantity|unit price, 10%% VAT")
    args = parser.parse_args()
    truth = next(
        t
        for t in gen.build(40, int(time.time()), date.today())
        if t.error_case == "clean" and t.variant == "digital" and not t.injection
    )
    truth.po_no = args.po
    truth.seller_tax_code = args.seller_tax_code or truth.seller_tax_code
    truth.seller_name = args.seller_name or truth.seller_name
    if args.line:
        truth.lines = []
        for item in args.line:
            name, quantity, price = item.split("|")
            amount = int(quantity) * int(price)
            truth.lines.append(gen.TruthLine(name, int(quantity), int(price), amount, 10))
        truth.subtotal = sum(ln.amount for ln in truth.lines)
        truth.vat_amount = truth.subtotal // 10
        truth.total_amount = truth.subtotal + truth.vat_amount
    truth.text = gen.render_text(truth)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(gen.render_pdf(truth))
    print(f"{args.out} invoice_no={truth.invoice_no}")


if __name__ == "__main__":
    main()
