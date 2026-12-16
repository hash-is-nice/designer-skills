---
name: image-optim
description: Batch converts heavy PNG, JPEG, TIFF or PSD exports into web-ready WebP (via cwebp), JPEG (via macOS sips) or AVIF (if avifenc is installed), stripping EXIF/XMP metadata and optionally auto-tuning quality to stay under a target KB cap (--max-kb) and width (--max-width). Use when asked to compress images for web, convert PNG/PSD to WebP, shrink image file size under a KB limit, or strip EXIF metadata.
---

# Image Optim

Batch convert bulky design exports into fast, web-ready WebP (or JPEG/AVIF) under a target file-size cap while stripping EXIF and XMP metadata.

## Script path rule

Always resolve `scripts/image_optim.py` **relative to this `SKILL.md` file's own directory**, never assume the current working directory (`cwd`).

Requires Python 3.8+ (stdlib only) plus `cwebp` for WebP (installed via Homebrew `webp`) or macOS built-in `sips` for JPEG/PSD/TIFF conversion.

## Runbook for agents

Prefer `--json` when reporting byte savings programmatically.

1. **Convert a folder of exports to WebP under 150 KB each (max 1600px wide):**
   ```bash
   python3 <skill-dir>/scripts/image_optim.py /path/to/exports --out /path/to/web-ready --format webp --max-kb 150 --max-width 1600 --json
   ```
2. **Default ICC preservation (EXIF/XMP stripped, Display P3 / sRGB colour profile preserved):**
   ```bash
   python3 <skill-dir>/scripts/image_optim.py /path/to/hero.png --out /path/to/web-ready --json
   ```
   - Pass `--strip-icc` only if you explicitly want to strip ICC profiles too (may shift wide-gamut Display P3 colours).
   - `--max-kb` uses binary KiB (`1024` bytes) with a quality floor of `20`.
   - Strictly read-only on source images.
   - Refuses to overwrite existing files in `--out` unless `--overwrite` is passed.
   - Reports `"hit_max_kb": false` if an image could not fit under `--max-kb` even at quality 20.
   - macOS-first: JPEG output, PSD/TIFF/HEIC input and `--max-width` rely on macOS `sips`; WebP uses `cwebp`; AVIF uses `avifenc` if installed.
3. **Self-test:**
   ```bash
   python3 <skill-dir>/scripts/image_optim.py --selftest
   ```

## Notes

- Everything runs locally with zero network calls. Code is MIT-licensed.
