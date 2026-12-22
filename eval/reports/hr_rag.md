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
