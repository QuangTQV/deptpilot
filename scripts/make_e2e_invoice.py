"""Write one clean, digital synthetic invoice PDF for the Playwright smoke test.

A fresh seed per run gives a new invoice number, so re-running the smoke test against
the same database does not trip the duplicate-invoice flag.
"""

import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval.generators import invoices as gen


def main() -> None:
    out = Path(sys.argv[1])
    seed = int(time.time())
    truth = next(
        t
        for t in gen.build(40, seed, date.today())
        if t.error_case == "clean" and t.variant == "digital" and not t.injection
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(gen.render_pdf(truth))
    print(f"{out} invoice_no={truth.invoice_no}")


if __name__ == "__main__":
    main()
