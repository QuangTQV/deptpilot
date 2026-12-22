# DeptPilot evaluation report

Generated 2026-12-22 12:54 UTC by `make eval` (seed 7). Provider chain: `fake`.

Offline mode uses `FakeProvider` (deterministic rules, no model) and `FakeEmbedding` (hashed word features). Those numbers measure the pipeline, not a model; rerun with a real provider configured to measure model quality.

**Run note:** Real embeddings (BAAI/bge-m3, CPU); answers still come from the offline stand-in.

## HR RAG

Dataset: 12 synthetic policy documents, 40 questions with a gold source passage (`eval/generators/hr_docs.py`, seed 7). Half of the documents are near-duplicate distractors (an intern handbook with the same wording and different numbers). Retrieval: hybrid vector + keyword, RRF k=60, top 5. Caveat: questions are template-generated and reuse the source wording, so this is an easy set; it checks the pipeline, not robustness to paraphrase.

| Metric | Value |
|---|---|
| recall@5 | 1.000 |
| MRR | 0.900 |
| gold passage ranked first | 0.800 |
| answered with a citation | 40/40 |
| citation points at a gold passage (of answered) | 32/40 |

Questions whose gold passage was not in the top 5:

- (none)

Questions not answered (no valid `[Cn]` citation, so the system says it does not know):

- (none)

Answer latency (retrieval + model): p50 0.27 s, p95 0.40 s.

### Questions in the employee's own words

24 hand-written questions that avoid the policy wording (`eval/generators/hr_questions.py`), embedder `sentence_transformers`. This is the number that says whether retrieval works; the set above only checks the pipeline.

| Metric | Value |
|---|---|
| recall@5 | 0.958 |
| MRR | 0.715 |
| gold passage ranked first | 0.500 |

Not in the top 5:

- Rủ bạn vào làm chung thì được gì?

Questions the policies do not answer: skipped (offline FakeProvider).

LLM-as-judge faithfulness: skipped (offline FakeProvider).

LLM usage (fake): 40 successful calls, 0 failed attempts, 19,770 input / 716 output tokens, estimated cost $0.0000 ($0.00000 per question; prices from `config/prices.yaml`).

_Run time: 49.4 s._
