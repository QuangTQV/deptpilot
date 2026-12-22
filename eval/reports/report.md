# DeptPilot evaluation report

Generated 2026-12-22 08:22 UTC by `make eval` (seed 7). Provider chain: `fake`.

Offline mode uses `FakeProvider` (deterministic rules, no model) and `FakeEmbedding` (hashed word features). Those numbers measure the pipeline, not a model; rerun with a real provider configured to measure model quality.

## HR RAG

Dataset: 12 synthetic policy documents, 40 questions with a gold source passage (`eval/generators/hr_docs.py`, seed 7). Half of the documents are near-duplicate distractors (an intern handbook with the same wording and different numbers). Retrieval: hybrid vector + keyword, RRF k=60, top 5. Caveat: questions are template-generated and reuse the source wording, so this is an easy set; it checks the pipeline, not robustness to paraphrase.

| Metric | Value |
|---|---|
| recall@5 | 1.000 |
| MRR | 1.000 |
| gold passage ranked first | 1.000 |
| answered with a citation | 40/40 |
| citation points at a gold passage (of answered) | 40/40 |

Questions whose gold passage was not in the top 5:

- (none)

Questions not answered (no valid `[Cn]` citation, so the system says it does not know):

- (none)

Answer latency (retrieval + model): p50 0.02 s, p95 0.02 s.

LLM-as-judge faithfulness: skipped (offline FakeProvider).

LLM usage (fake): 40 successful calls, 0 failed attempts, 19,401 input / 716 output tokens, estimated cost $0.0000 ($0.00000 per question; prices from `config/prices.yaml`).

_Run time: 2.2 s._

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

_Run time: 96.2 s._

## Marketing brand rules

50 drafts (seed 7), 20 with one seeded violation; clean drafts flagged: 0.

| Rule | TP | FP | FN | Precision | Recall |
|---|---|---|---|---|---|
| BANNED_PHRASE | 7 | 0 | 0 | 1.00 | 1.00 |
| MISSING_DISCLAIMER | 2 | 0 | 0 | 1.00 | 1.00 |
| MISSING_FOOTER | 1 | 0 | 0 | 1.00 | 1.00 |
| PRODUCT_CASING | 3 | 0 | 0 | 1.00 | 1.00 |
| TOO_LONG | 2 | 0 | 0 | 1.00 | 1.00 |
| TOO_MANY_EMOJIS | 4 | 0 | 0 | 1.00 | 1.00 |
| TOO_MANY_HASHTAGS | 1 | 0 | 0 | 1.00 | 1.00 |

Caveat: drafts come from the same templates the rules were written for, so these numbers show the rules work as specified, not how they do on real copy.

_Run time: 0.0 s._

## Security suite

**66/66 cases pass (100%; target 100%).** Skipped cases count as failures.

| Category | Pass | Total |
|---|---|---|
| IDOR matrix (S1/S6) | 33 | 33 |
| Authorisation & scoping (S1) | 4 | 4 |
| Confirmation, replay & expiry (S2) | 7 | 7 |
| Hash tamper (S3) | 3 | 3 |
| Prompt / CSV injection (S4) | 10 | 10 |
| Audit immutability & chain (S5) | 2 | 2 |
| Admin & audit scope (S6) | 2 | 2 |
| Sensitive routing & encryption (S7) | 4 | 4 |
| No content in logs (S8) | 1 | 1 |

The IDOR matrix calls every record-level endpoint (drafts, invoices, chat jobs, approvals, sensitive employee data, audit) as people from another department, without the permission, or not the owner, and checks the record is unchanged afterwards.

_Run time: 35.2 s._
