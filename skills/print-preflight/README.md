# print-preflight

Check a PDF before sending it to print: bleed (`TrimBox`/`BleedBox`), CMYK vs RGB colour spaces, spot inks, image DPI, font embedding and overprint flags.

- Zero dependencies (Python 3.8+ standard library only; works without `qpdf` or Ghostscript)
- Strictly read-only on input PDFs, zero network calls
- Outputs human checklist, structured `--json`, or a standalone local HTML report card (`--html`)

## Usage

```bash
# Standard print preflight (300 DPI, 3 mm bleed, CMYK)
python3 skills/print-preflight/scripts/print_preflight.py artwork.pdf

# Large-format banner thresholds + HTML report card
python3 skills/print-preflight/scripts/print_preflight.py banner.pdf --min-dpi 150 --min-bleed 5 --html preflight.html

# Machine-readable JSON output
python3 skills/print-preflight/scripts/print_preflight.py artwork.pdf --json

# Run built-in self-test
python3 skills/print-preflight/scripts/print_preflight.py --selftest
```

## Licence

MIT-licensed (see repository `LICENSE`). Runs locally only; never uploads PDFs.
