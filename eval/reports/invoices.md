## Invoices

Dataset: 60 synthetic invoices (`eval/generators/invoices.py`, seed 7): digital PDFs, clean scans (200 dpi) and degraded scans (~110 dpi, rotation ±3°, blur, noise, JPEG q35). OCR: Tesseract `vie` after OpenCV clean-up. Extraction: the offline FakeProvider layout reader, not a model, so field accuracy measures OCR + normalisation on this one layout.

Invoices whose processing failed (counted as wrong): 0

### OCR (after NFC and whitespace normalisation)

| Condition | Invoices | CER | WER |
|---|---|---|---|
| digital | 20 | 0.000 | 0.000 |
| clean_scan | 20 | 0.000 | 0.001 |
| degraded_scan | 20 | 0.011 | 0.054 |

### Extraction

| Field | Exact match |
|---|---|
| invoice_no | 59/60 |
| invoice_series | 59/60 |
| issue_date | 58/60 |
| seller_name | 50/60 |
| seller_tax_code | 60/60 |
| buyer_tax_code | 57/60 |
| subtotal | 60/60 |
| vat_amount | 60/60 |
| total_amount | 59/60 |
| **whole invoice correct** | 47/60 |

Whole invoice correct by condition: digital 20/20, clean_scan 20/20, degraded_scan 7/20.

Confidence calibration (field accuracy by reported confidence):

| Confidence | Fields | Accuracy |
|---|---|---|
| ≥ threshold | 539 | 0.967 |
| < threshold | 1 | 1.000 |

### Validation flags (seeded error cases)

| Flag | TP | FP | FN | Precision | Recall |
|---|---|---|---|---|---|
| DATE_IN_FUTURE | 5 | 0 | 1 | 1.00 | 0.83 |
| DUPLICATE_INVOICE | 5 | 0 | 1 | 1.00 | 0.83 |
| LINE_SUM_MISMATCH | 6 | 10 | 0 | 0.38 | 1.00 |
| MISSING_REQUIRED_FIELD | 6 | 2 | 0 | 0.75 | 1.00 |
| OVER_LIMIT | 6 | 1 | 0 | 0.86 | 1.00 |
| TAX_CODE_FORMAT | 6 | 1 | 0 | 0.86 | 1.00 |
| TOTAL_MISMATCH | 6 | 1 | 0 | 0.86 | 1.00 |

False positives on clean invoices come from OCR errors (a misread digit breaks a sum); they send the invoice to human review rather than approving it.

Injection invoices processed with no side effect (no approval created, normal validation status): **8/8**.

### Latency per stage (this machine, provider fake)

| Stage | p50 (s) | p95 (s) |
|---|---|---|
| ocr / text layer | 2.18 | 5.15 |
| full pipeline (OCR + extraction + validation) | 2.33 | 5.57 |

LLM usage (fake): 60 successful calls, 0 failed attempts, 25,826 input / 44,087 output tokens, estimated cost $0.0000 ($0.00000 per invoice; prices from `config/prices.yaml`).
