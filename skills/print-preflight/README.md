# print-preflight

Run a print check on a PDF before emailing it to the printers. It inspects `TrimBox` and `BleedBox` (3 mm minimum by default), checks for stray RGB colour spaces or drawing operators in a CMYK job, lists spot/separation inks, estimates placed image DPI (300 DPI minimum by default), checks whether fonts are embedded and flags active overprint settings.

No `qpdf` or Ghostscript needed: it parses the PDF directly in Python 3.8+ standard library, leaves the source file untouched, and exits `4` when the report comes back `FAIL` (useful for scripts or CI).

## Usage

```bash
# Standard print check (300 DPI, 3 mm bleed, CMYK)
python3 skills/print-preflight/scripts/print_preflight.py artwork.pdf

# Large-format banner thresholds + local HTML report card
python3 skills/print-preflight/scripts/print_preflight.py banner.pdf --min-dpi 150 --min-bleed 5 --html preflight.html

# JSON output
python3 skills/print-preflight/scripts/print_preflight.py artwork.pdf --json

# Self-test
python3 skills/print-preflight/scripts/print_preflight.py --selftest
```

## Licence

MIT (see `LICENSE`). Runs locally and never uploads PDFs.
