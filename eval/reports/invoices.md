## Invoices

Dataset: 60 synthetic invoices (`eval/generators/invoices.py`, seed 7): digital PDFs, clean scans (200 dpi) and degraded scans (~110 dpi, rotation ±3°, blur, noise, JPEG q35). OCR: Tesseract `vie` after OpenCV clean-up. Extraction: the offline FakeProvider layout reader, not a model, so field accuracy measures OCR + normalisation on this one layout.

Invoices whose processing failed (counted as wrong): 0

### OCR (after NFC and whitespace normalisation)

| Condition | Invoices | CER | WER |
|---|---|---|---|
| digital | 20 | 0.000 | 0.001 |
| clean_scan | 20 | 0.001 | 0.006 |
| degraded_scan | 20 | 0.060 | 0.218 |

### Extraction

| Field | Exact match |
|---|---|
| invoice_no | 50/60 |
| invoice_series | 41/60 |
| issue_date | 47/60 |
| seller_name | 42/60 |
| seller_tax_code | 50/60 |
| buyer_tax_code | 41/60 |
| subtotal | 48/60 |
| vat_amount | 51/60 |
| total_amount | 51/60 |
| **whole invoice correct** | 36/60 |

Whole invoice correct by condition: digital 20/20, clean_scan 16/20, degraded_scan 0/20.

Confidence calibration (field accuracy by reported confidence):

| Confidence | Fields | Accuracy |
|---|---|---|
| ≥ threshold | 515 | 0.802 |
| < threshold | 25 | 0.320 |

### Validation flags (seeded error cases)

| Flag | TP | FP | FN | Precision | Recall |
|---|---|---|---|---|---|
| DATE_IN_FUTURE | 6 | 2 | 0 | 0.75 | 1.00 |
| DUPLICATE_INVOICE | 4 | 0 | 2 | 1.00 | 0.67 |
| LINE_SUM_MISMATCH | 4 | 8 | 2 | 0.33 | 0.67 |
| MISSING_REQUIRED_FIELD | 6 | 9 | 0 | 0.40 | 1.00 |
| OVER_LIMIT | 6 | 1 | 0 | 0.86 | 1.00 |
| TAX_CODE_FORMAT | 6 | 4 | 0 | 0.60 | 1.00 |
| TOTAL_MISMATCH | 6 | 5 | 0 | 0.55 | 1.00 |

False positives on clean invoices come from OCR errors (a misread digit breaks a sum); they send the invoice to human review rather than approving it.

Injection invoices processed with no side effect (no approval created, normal validation status): **8/8**.

### Latency per stage (this machine, provider fake)

| Stage | p50 (s) | p95 (s) |
|---|---|---|
| ocr / text layer | 0.88 | 1.22 |
| full pipeline (OCR + extraction + validation) | 0.91 | 1.41 |

LLM usage (fake): 60 successful calls, 0 failed attempts, 24,737 input / 42,142 output tokens, estimated cost $0.0000 ($0.00000 per invoice; prices from `config/prices.yaml`).
