# ADR-0013: Reading bad scans

Status: accepted. Changes the clean-up step of ADR-0009.

## Context

No degraded scan (110 dpi, tilted, noisy, JPEG) was read fully right. The clean-up itself was part of
the problem: non-local-means denoising erased thin strokes and accents and took most of the time,
and the skew angle came from a bounding rectangle, which speckle noise throws off.

## Decisions

1. **Deskew by projection profile.** The best angle is the one where row sums change most sharply.
   It runs on a small copy, so it is cheap.
2. **A light Gaussian blur instead of denoising.** Compared on 6 degraded scans from a development
   seed (21), not the reported one (7): character error rate 3.4 % → 1.1 %, 29 s → 4.5 s per page
   with six pages read in parallel on a laptop.
3. **Vision mode is optional** (`vision: true` in `config/accounting.yaml`): scanned pages go to the
   model next to the OCR text. Images are untrusted input like the text, and the call still offers no
   tools. It is off by default because it needs a vision model. Measured with `qwen2.5vl:7b`
   (`eval/reports/kaggle/extraction.md`): degraded scans fully right 6/20 → 13/20, none made worse,
   about 25 % slower. Turn it on wherever the local model accepts images.

## Rejected

- **Reading every page twice and distrusting differences.** Both passes make the same mistakes: on
  14 degraded scans it pointed at 2 of 9 wrong fields and raised 5 false alarms.
