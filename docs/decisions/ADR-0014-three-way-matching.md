# ADR-0014: Three-way matching

Status: accepted.

## Context

An invoice can be read perfectly and still be wrong: a higher price than agreed, more units than
arrived, or the same delivery billed twice. Finding that needs the purchase order and the receipt.

## Decisions

1. **Code compares, a model does not.** Pairing and arithmetic are pure functions
   (`app/modules/accounting/matching.py`), so a result can be explained and repeated.
2. **Pairing by text score with hard specification rules.** `A4`/`A3` or `70gsm`/`80gsm` are different
   products however similar the names are. An equal price only strengthens a plausible match. Close
   candidates are reported as ambiguous.
3. **Confirmed names are remembered per vendor** (`item_aliases`), keyed by vendor tax code, so one
   vendor's naming cannot affect another's.
4. **Quantities are checked against goods received**, minus what other approved invoices already
   billed. Approval compares again while holding the order's row lock, so two invoices for the same
   delivery cannot both pass, even when approved at the same moment.
5. **Approval is bound to the comparison too**: `fields_hash` covers it, so a changed result needs a
   new look.
6. **Separation of duties.** Accounting enters orders; the ordering department records receipts; the
   person who entered an order cannot receive it. Only an accounting manager can accept a price or
   quantity difference, with a written reason that goes to the audit log.
7. **An invoice that names no order is left alone.** Rent or internet bills have none.

## Consequences

- An invoice that should name an order but does not is not caught. A "no order, no pay" limit would
  need a policy decision per company.
- Unit conversion (a box against its pieces) is not handled: such lines show up as differences.
- Partial returns and credit notes are not modelled.
