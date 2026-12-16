# image-optim

Batch convert heavy PNG, JPEG, TIFF or PSD exports into web-ready WebP (or JPEG/AVIF), stripping EXIF metadata and auto-tuning quality to hit a target KB cap.

- Zero `pip` dependencies (Python 3.8+ stdlib + `cwebp` and macOS `sips`; optional `avifenc`; macOS-first for JPEG/PSD/TIFF/`--max-width`)
- Binary-searches quality automatically when `--max-kb` (KiB, `1024` bytes) is passed
- Preserves ICC colour profiles by default while stripping EXIF/XMP camera and location metadata (`--strip-icc` to strip ICC too)
- Strictly read-only on source artwork

## Usage

```bash
# Convert a folder to WebP under 150 KB each, max 1600px wide
python3 skills/image-optim/scripts/image_optim.py ./raw-exports --out ./web-ready --max-kb 150 --max-width 1600

# Run built-in self-test
python3 skills/image-optim/scripts/image_optim.py --selftest
```

## Licence

MIT-licensed (see repository `LICENSE`). Runs completely locally with no network calls.
