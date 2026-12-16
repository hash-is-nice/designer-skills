# image-optim

Shrink heavy PNG, JPEG, TIFF or PSD exports into web-ready WebP (via `cwebp`), JPEG (via macOS `sips`) or AVIF (if `avifenc` is installed). Pass `--max-kb` (measured in KiB, 1024 bytes) and it binary-searches the quality setting down to a floor of 20 until each image fits under your size cap.

EXIF and XMP metadata (camera and location tags) are stripped automatically, while ICC colour profiles stay intact by default so Display P3 designer exports do not shift colour. Pass `--strip-icc` if you want those stripped too. macOS-first for JPEG, PSD/TIFF/HEIC conversion and `--max-width`.

## Usage

```bash
# Convert a folder to WebP under 150 KiB each, max 1600 px wide
python3 skills/image-optim/scripts/image_optim.py ./raw-exports --out ./web-ready --max-kb 150 --max-width 1600

# Self-test
python3 skills/image-optim/scripts/image_optim.py --selftest
```

## Licence

MIT (see `LICENSE`). Runs locally with no network calls.
