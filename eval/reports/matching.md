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
