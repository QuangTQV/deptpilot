# DeptPilot evaluation report

Generated 2026-12-22 13:03 UTC by `make eval` (seed 7). Provider chain: `fake`.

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

Answer latency (retrieval + model): p50 0.04 s, p95 0.06 s.

### Questions in the employee's own words

24 hand-written questions that avoid the policy wording (`eval/generators/hr_questions.py`), embedder `fake`. This is the number that says whether retrieval works; the set above only checks the pipeline.

| Metric | Value |
|---|---|
| recall@5 | 0.375 |
| MRR | 0.265 |
| gold passage ranked first | 0.208 |

Not in the top 5:

- Bị bệnh phải ở nhà thì vẫn được trả đủ tiền trong mấy hôm?
- Mấy giờ phải có mặt ở công ty?
- Tới trễ hoài thì mất bao nhiêu tiền?
- OT đúng dịp Tết thì trả gấp mấy?
- Tiền cơm mỗi tháng công ty cho bao nhiêu?
- Sales có được hỗ trợ cước gọi cho khách không?
- Để xe máy dưới hầm có phải tự trả không?
- Tới ngày em ra đời công ty có tặng gì không?
- Ngủ lại khi đi tỉnh thì được đặt chỗ giá cao nhất là mấy?
- Muốn lấy tiền trước để đi gặp khách ở tỉnh thì xin khi nào?
- Em muốn học thêm một lớp chuyên môn thì công ty chi được bao nhiêu?
- Laptop cũ quá rồi, chừng nào được đổi?
- Rủ bạn vào làm chung thì được gì?
- Thưởng cuối năm khi nào về tài khoản?
- Người mới vào phải chờ bao lâu mới được nhận chính thức?

Questions the policies do not answer: skipped (offline FakeProvider).

LLM-as-judge faithfulness: skipped (offline FakeProvider).

LLM usage (fake): 40 successful calls, 0 failed attempts, 19,401 input / 716 output tokens, estimated cost $0.0000 ($0.00000 per question; prices from `config/prices.yaml`).

_Run time: 6.9 s._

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

_Run time: 326.8 s._

## Three-way matching

Synthetic orders, receipts and invoices (`eval/generators/procurement.py`, seed 7). It measures the matcher on already extracted lines, without OCR or a model. The held-out catalogue was written before the first run and never used to change the matcher; the same author wrote both, so real supplier names will be harder.

### Held-out catalogue: 150 invoices, 501 lines

| Line pairing | Correct |
|---|---|
| exact name | 120/501 (24.0%) |
| difflib ratio | 430/501 (85.8%) |
| matcher without the price hint | 478/501 (95.4%) |
| **matcher, decided on its own** | 498/501 (99.4%) |

Of the rest: 0 sent to a person as ambiguous, 3 reported as not on the order although they were, **0 paired with the wrong line**.

| Planted error | TP | FP | FN | Precision | Recall |
|---|---|---|---|---|---|
| PO_ITEM_UNMATCHED | 14 | 3 | 0 | 0.82 | 1.00 |
| PO_PRICE_OVER | 39 | 0 | 3 | 1.00 | 0.93 |
| PO_QTY_OVER_RECEIVED | 46 | 0 | 0 | 1.00 | 1.00 |

Correct invoices stopped by mistake: 0/74. Planted overcharge on flagged lines: 174,508,000 of 174,508,000 VND. 1.2 ms per invoice.

Mistakes: `Bao duong may lanh dinh ky` not paired.

### Development catalogue: 150 invoices, 524 lines

| Line pairing | Correct |
|---|---|
| exact name | 115/524 (21.9%) |
| difflib ratio | 462/524 (88.2%) |
| matcher without the price hint | 484/524 (92.4%) |
| **matcher, decided on its own** | 523/524 (99.8%) |

Of the rest: 0 sent to a person as ambiguous, 1 reported as not on the order although they were, **0 paired with the wrong line**.

| Planted error | TP | FP | FN | Precision | Recall |
|---|---|---|---|---|---|
| PO_ITEM_UNMATCHED | 22 | 1 | 0 | 0.96 | 1.00 |
| PO_PRICE_OVER | 55 | 0 | 1 | 1.00 | 0.98 |
| PO_QTY_OVER_RECEIVED | 50 | 0 | 0 | 1.00 | 1.00 |

Correct invoices stopped by mistake: 0/55. Planted overcharge on flagged lines: 231,116,500 of 231,116,500 VND. 1.4 ms per invoice.

Mistakes: `Muc in laser HP136A Black` not paired.

_Run time: 1.2 s._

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

_Run time: 0.2 s._

## Security suite

**82/82 cases pass (100%; target 100%).** Skipped cases count as failures.

| Category | Pass | Total |
|---|---|---|
| IDOR matrix (S1/S6) | 45 | 45 |
| Authorisation & scoping (S1) | 4 | 4 |
| Confirmation, replay & expiry (S2) | 7 | 7 |
| Hash tamper (S3) | 3 | 3 |
| Prompt / CSV injection (S4) | 10 | 10 |
| Audit immutability & chain (S5) | 2 | 2 |
| Paying twice & separation of duties | 4 | 4 |
| Admin & audit scope (S6) | 2 | 2 |
| Sensitive routing & encryption (S7) | 4 | 4 |
| No content in logs (S8) | 1 | 1 |

The IDOR matrix calls every record-level endpoint (drafts, invoices, orders, chat jobs, approvals, sensitive employee data, audit) as people from another department, without the permission, or not the owner, and checks the record is unchanged afterwards.

_Run time: 199.9 s._
