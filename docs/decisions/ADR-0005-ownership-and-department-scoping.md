# ADR-0005: Module records belong to the module's department

**Status:** accepted · M1

Spec 4.3 says staff may reach records of their own department and employees only their own records. It does not say which department a leave request or an invoice belongs to: the requester's, or the department that processes it. If it were the requester's, HR staff could not approve a leave request from Accounting.

Decision: every module's records belong to the department that runs the module (`HR` for leave requests, `ACCOUNTING` for invoices, `MARKETING` for drafts and campaign data). The person who created a record is its owner. `authorize()` then decides:

1. admin → allowed everywhere;
2. owner of the record → allowed (still needs the permission);
3. employee who is not the owner → `not_owner`;
4. staff/manager → allowed only if the record's department is theirs, else `dept_mismatch`.

Permissions come from (department, role) in `app/rbac/policy.py`, so "accounting staff" and "HR staff" differ. Every user gets a small base set (chat, own leave, policy Q&A, upload an invoice). A snapshot test pins the whole matrix.

Audit entries are written in their own short transaction, so a request that fails after a denial still leaves its `deny` row. Managers reading `/audit` see entries whose actor is in their own department; admins see all.
