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