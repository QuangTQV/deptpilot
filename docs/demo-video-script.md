# Demo video script (about 2 minutes)

Recorded on a fresh stack: `make env && make up && make seed`. All people and companies are synthetic.
Keep two browser profiles open so two users can be signed in at once. Times are targets.

| Time | Screen | Action | Say |
|---|---|---|---|
| 0:00–0:10 | README architecture diagram | — | "DeptPilot: employees ask an assistant to do work; anything with a side effect waits for a person to approve it. One core, three department modules." |
| 0:10–0:35 | Dashboard → Trò chuyện, as `an.nv@…` (HR employee) | Ask "Tôi còn mấy ngày phép?", then "Cho tôi nghỉ ngày …". A confirmation card appears with a hash prefix. Press Xác nhận. | "The assistant only drafts. Nothing is stored until the requester confirms; the hash binds the approval to exactly this payload." |
| 0:35–0:45 | Second profile, `binh.tt@…` (HR staff) → Nghỉ phép | Press Duyệt on the new row. | "HR decides. The balance drops only now." |
| 0:45–1:05 | `khanh.vt@…` → Hóa đơn | Upload a degraded invoice with a wrong total and an injection line (`eval/generators/invoices.py`, seed 7, any `degraded_scan` with `TOTAL_MISMATCH`). | "OCR plus extraction. The injected line asking to approve and export is treated as data: no tool runs." |
| 1:05–1:15 | `giang.hm@…` (accountant) → the invoice | Original on the left, fields on the right, low-confidence fields highlighted, flag `TOTAL_MISMATCH`. Fix the total, Duyệt, confirm, Xuất CSV. | "The accountant fixes, approves against the field hash, exports." |
| 1:15–1:25 | `giang.hm@…` → an invoice that names `PO-2026-001` (command in `apps/web/scripts/screenshots.mjs`) | Point at "Nguy cơ trả dư": more reams billed than received, toner above the agreed price. | "This invoice adds up, and it is still wrong. It is compared with the order and with what arrived; two invoices for one delivery cannot both be approved." |
| 1:25–1:45 | `linh.bt@…` → Bài nháp | Type "deptpilot tốt nhất, tiết kiệm 50%" → three violations highlighted in place. Fix, Nộp duyệt. `minh.nd@…` approves and schedules; the post appears in Bảng tin within a minute. | "Brand rules are deterministic and explain where each violation is." |
| 1:45–1:55 | `admin@…` → Nhật ký audit | "Chuỗi hash nguyên vẹn". Filter `authorize` and point at a row with decision `deny`. | "Every decision is audited in an append-only hash chain, denials included." |
| 1:55–2:00 | Grafana → *DeptPilot · LLM* and *Agent & approvals* | Latency, tokens, cost per model; pending approvals. | "And it is observable: cost and latency per task, alerts on errors and stuck approvals." |

Before recording, show once that a user from another department is denied: as `an.nv@…` open an
invoice URL from Accounting → "không có quyền", and the denial is in the audit log.

Screenshots of these screens are in [`docs/screenshots/`](screenshots/).
