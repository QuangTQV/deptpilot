# DeptPilot evaluation report

Generated 2026-12-22 08:19 UTC by `make eval` (seed 7). Provider chain: `local`.

Offline mode uses `FakeProvider` (deterministic rules, no model) and `FakeEmbedding` (hashed word features). Those numbers measure the pipeline, not a model; rerun with a real provider configured to measure model quality.

**Run note:** Provider chain local = OpenRouter qwen/qwen3.5-9b, reasoning disabled (LOCAL_LLM_EXTRA_BODY). Measurement only: the OpenRouter endpoint was configured as the local provider so that tasks marked sensitive (invoice extraction) could run; all data is synthetic. A real deployment must keep sensitive tasks on a self-hosted model.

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

Answer latency (retrieval + model): p50 1.17 s, p95 3.26 s.

### Faithfulness (LLM-as-judge)

Judged by the same model (local (qwen/qwen3.5-9b)), asked YES/NO whether every claim is stated in the retrieved passages. A small model judging itself is a weak check; read it as a smoke signal, not a quality score.

| Verdict | Answers |
|---|---|
| supported (YES) | 39 |
| not supported (NO) | 1 |
| unparseable reply | 0 |

Answers judged not supported:

- Cho tôi hỏi: đi muộn quá số lần cho phép thì bị trừ bao nhiêu tiền mỗi lần?

LLM usage (local (qwen/qwen3.5-9b)): 40 successful calls, 0 failed attempts, 26,765 input / 1,735 output tokens, estimated cost $0.0025 ($0.00006 per question; prices from `config/prices.yaml`).

_Run time: 104.1 s._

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

_Run time: 392.7 s._
