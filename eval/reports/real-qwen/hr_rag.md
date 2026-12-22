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
