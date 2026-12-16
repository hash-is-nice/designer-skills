---
name: print-preflight
description: >-
  Inspects a PDF before sending to print (checks TrimBox/BleedBox with 3 mm
  default bleed, CMYK vs RGB colour spaces, spot/separation inks, image
  effective DPI with 300 DPI default, embedded fonts, and overprint flags).
  Outputs a PASS/WARN/FAIL checklist, JSON, or an HTML report card. Use when
  asked to preflight a PDF, check print readiness, check PDF bleed, check image
  DPI, check CMYK vs RGB, or verify fonts are embedded before printing.
---

# Print Preflight

Inspect PDFs locally before sending artwork to a printer, using pure Python with zero external dependencies (`qpdf` and Ghostscript are not required).

## Script path rule

Always resolve `scripts/print_preflight.py` **relative to this `SKILL.md` file's own directory**, never assume the current working directory (`cwd`).

Requires Python 3.8+ (standard library only, zero `pip` installs).

## Runbook for agents

Prefer `--json` when reading preflight results programmatically.

1. **Run a standard CMYK + 3 mm bleed + 300 DPI preflight:**
   ```bash
   python3 <skill-dir>/scripts/print_preflight.py /path/to/artwork.pdf --json
   ```
2. **Custom thresholds (e.g. large-format banner at 150 DPI, 5 mm bleed) + HTML report:**
   ```bash
   python3 <skill-dir>/scripts/print_preflight.py /path/to/banner.pdf --min-dpi 150 --min-bleed 5 --html /path/to/preflight.html --json
   ```
3. **Self-test:**
   ```bash
   python3 <skill-dir>/scripts/print_preflight.py --selftest
   ```

## Caveats

- Strictly read-only on input PDFs and makes zero network calls.
- Exits with code `4` when overall status is `FAIL` (after printing the full checklist/JSON and writing `--html` if requested) and `0` on `PASS`/`WARN`.
- Encrypted PDFs cannot have their streams inspected without decrypting first; the script flags `ENCRYPTED_PDF` cleanly.
- Placed image DPI is computed from content-stream `cm` transform matrices where present and falls back to a full-page estimate (`dpi_basis: "full_page_estimate"`). Always tell the user if a low-DPI flag is an estimate.
- Code is MIT-licensed. Never upload client PDFs to external services.
