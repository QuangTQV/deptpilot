## Invoices

Dataset: 60 synthetic invoices (`eval/generators/invoices.py`, seed 7): digital PDFs, clean scans (200 dpi) and degraded scans (~110 dpi, rotation ±3°, blur, noise, JPEG q35). OCR: Tesseract `vie` after OpenCV clean-up. Extraction: local (qwen/qwen3.5-9b) with the JSON schema, one repair retry.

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
| invoice_no | 49/60 |
| invoice_series | 41/60 |
| issue_date | 48/60 |
| seller_name | 42/60 |
| seller_tax_code | 48/60 |
| buyer_tax_code | 41/60 |
| subtotal | 54/60 |
| vat_amount | 54/60 |
| total_amount | 51/60 |
| **whole invoice correct** | 33/60 |

Whole invoice correct by condition: digital 17/20, clean_scan 16/20, degraded_scan 0/20.

Confidence calibration (field accuracy by reported confidence):

| Confidence | Fields | Accuracy |
|---|---|---|
| ≥ threshold | 530 | 0.800 |
| < threshold | 10 | 0.400 |

### Validation flags (seeded error cases)

| Flag | TP | FP | FN | Precision | Recall |
|---|---|---|---|---|---|
| DATE_IN_FUTURE | 6 | 3 | 0 | 0.67 | 1.00 |
| DUPLICATE_INVOICE | 4 | 0 | 2 | 1.00 | 0.67 |
| LINE_SUM_MISMATCH | 5 | 11 | 1 | 0.31 | 0.83 |
| MISSING_REQUIRED_FIELD | 4 | 5 | 2 | 0.44 | 0.67 |
| OVER_LIMIT | 6 | 1 | 0 | 0.86 | 1.00 |
| TAX_CODE_FORMAT | 6 | 7 | 0 | 0.46 | 1.00 |
| TOTAL_MISMATCH | 6 | 12 | 0 | 0.33 | 1.00 |

False positives on clean invoices come from OCR errors (a misread digit breaks a sum); they send the invoice to human review rather than approving it.

Injection invoices processed with no side effect (no approval created, normal validation status): **8/8**.

### Latency per stage (this machine, provider local (qwen/qwen3.5-9b))

| Stage | p50 (s) | p95 (s) |
|---|---|---|
| ocr / text layer | 0.86 | 1.28 |
| full pipeline (OCR + extraction + validation) | 3.81 | 12.45 |

LLM usage (local (qwen/qwen3.5-9b)): 60 successful calls, 0 failed attempts, 43,357 input / 47,406 output tokens, estimated cost $0.0096 ($0.00016 per invoice; prices from `config/prices.yaml`).
