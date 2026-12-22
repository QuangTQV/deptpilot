# Invoice extraction: OCR text against OCR text + image

Model `qwen2.5vl:7b`, 60 synthetic invoices, seed 7 (`eval/extraction_bench.py`). One run, temperature 0.

| Whole invoice correct | OCR text only | OCR text + page image |
|---|---|---|
| digital | 18/20 | 18/20 |
| clean_scan | 18/20 | 18/20 |
| degraded_scan | 6/20 | 13/20 |
| all | 42/60 | 49/60 |

| Field errors | OCR text only | OCR text + page image |
|---|---|---|
| invoice_no | 7 | 6 |
| invoice_series | 1 | 4 |
| issue_date | 6 | 0 |
| seller_name | 10 | 6 |
| seller_tax_code | 0 | 0 |
| buyer_tax_code | 3 | 0 |
| subtotal | 0 | 0 |
| vat_amount | 0 | 0 |
| total_amount | 1 | 1 |

- OCR text only: 0 failed calls, median 26.2 s per invoice (requests ran in parallel)
- OCR text + page image: 0 failed calls, median 32.5 s per invoice (requests ran in parallel)

Run on Kaggle (one T4, Ollama, `eval/kaggle/extraction_bench.ipynb`) on 2026-12-22.

Paired by invoice: the page image fixed 7 invoices (all degraded scans) and broke none. It did add
an `invoice_series` error to 3 invoices that already had another wrong field. Digital PDFs have a
text layer and no image, so both columns are the same prompt there. One run of 60 invoices from one
layout: read it as a direction, not a measured rate.
