# DeptPilot evaluation report

Generated 2026-12-21 09:03 UTC by `make eval` (seed 7). Provider chain: `fake`.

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

_Run time: 0.6 s._
