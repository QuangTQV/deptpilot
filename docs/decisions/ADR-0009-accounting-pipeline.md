# ADR-0009: Accounting pipeline choices

Status: accepted (M4)

## Decisions

1. **OCR engine: Tesseract `vie` only.** PaddleOCR (spec default) pulls a deep-learning
   runtime of several hundred MB into the worker image. Tesseract plus OpenCV clean-up
   (upscale small scans, denoise, deskew by minimum-area rectangle) is light and its
   accuracy is measured per condition in the eval report. Swapping engines only touches
   `app/modules/accounting/ocr.py`.
2. **Routing is per page**: a PDF page with at least 40 characters of text layer is read
   directly (no OCR); other pages are rendered at 300 dpi and OCR'd. `source_type` records
   `text_layer`, `ocr` or `mixed`.
3. **Extraction is a structured gateway task without tools**, with the OCR text fenced as
   untrusted data and sent with `sensitivity="sensitive"`, so only local providers receive
   invoice contents. A configuration with only cloud providers fails closed.
4. **Values are extracted raw and normalised in code.** Number rule: with both separators,
   the last one is the decimal mark; a repeated separator, or one followed by exactly three
   digits in VND, is a thousands separator; otherwise one separator followed by 1–2 digits
   is a decimal mark.
5. **Tax codes: format only** (10 digits, or 13 as `XXXXXXXXXX-XXX`). No checksum, because
   no verified algorithm and sample set were available (spec allows this).
6. **Ownership**: an invoice belongs to the uploader's department (the cost centre that
   expense limits apply to). Review, approval and export rights come from the ACCOUNTING
   department; ownership never grants approval, and an uploader cannot approve their own
   invoice.
7. **Blocking vs acknowledgeable flags**: `OVER_LIMIT`, `LOW_CONFIDENCE:*` and
   `DATE_TOO_OLD` are judgement calls a reviewer may approve despite; every other flag must
   be fixed (by editing fields, each edit audited) before an approval card is even created.
8. **Hash binding to the reviewed values**: approve/reject tools carry `fields_hash`
   (sha256 of the canonical extracted JSON). Any edit after the card was created changes
   the hash, so the stored approval is refused when executed.
9. **Duplicates**: `dedupe_key = sha256(seller_tax_code|series|no|date|total)` with a unique
   index; the second copy keeps `dedupe_key = NULL` and gets `DUPLICATE_INVOICE`. Rejecting
   an invoice clears its key so a corrected copy can be resubmitted.
10. **Exports** are CSV (UTF-8 with BOM for Excel) or XLSX, stored in object storage under
    `exports/`, downloadable only with `invoice:export`, every download audited. Cells
    starting with `= + - @`, tab or CR are prefixed with `'` (formula injection).
11. **Synthetic invoices are drawn with PyMuPDF** instead of WeasyPrint, avoiding Pango and
    Cairo system packages; degraded scans are made with Pillow/NumPy.
12. **Chat uploads**: a file sent to the Telegram bot is staged in object storage and only
    becomes an invoice after the sender confirms the `upload_invoice` card.

## Consequences

- With the offline FakeProvider, extraction is a layout reader for the synthetic invoices
  only; real-world accuracy needs a configured model and a fresh `make eval`.
- Invoice processing shares the `agent` queue; heavy OCR load can delay chat replies. A
  separate queue/worker is a configuration change if needed.
