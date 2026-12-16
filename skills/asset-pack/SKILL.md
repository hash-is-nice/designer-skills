---
name: asset-pack
description: Batch resizes and aspect-safe centre-crops master artwork into favicon packs (including multi-size favicon.ico), social media sizes (OG 1200x630, Instagram square/portrait, TikTok/Reels 1080x1920), responsive web widths, or custom WIDTHxHEIGHT specs using macOS built-in sips. Use when asked to export favicons, social cards, OG images, TikTok/Instagram crops, or batch resize artwork.
---

# Asset Pack

Generate tidy favicon bundles (with real `favicon.ico`), social media crops, web widths or custom dimensions from a single master image without distorting aspect ratios.

## Script path rule

Always resolve `scripts/asset_pack.py` **relative to this `SKILL.md` file's own directory**, never assume the current working directory (`cwd`).

Requires Python 3.8+ (stdlib only) and macOS built-in `sips`.

## Runbook for agents

Prefer `--json` when reading export manifests programmatically.

1. **List available presets:**
   ```bash
   python3 <skill-dir>/scripts/asset_pack.py --list-presets --json
   ```
2. **Generate a favicon bundle + social crops:**
   ```bash
   python3 <skill-dir>/scripts/asset_pack.py /path/to/master.png --preset favicon --preset social --out /path/to/exports --json
   ```
3. **Custom aspect-safe cover crops:**
   ```bash
   python3 <skill-dir>/scripts/asset_pack.py /path/to/master.png --size 1200x630 --size 1080x1920 --out /path/to/exports --json
   ```
   - Never modifies the source image.
   - Refuses to overwrite existing files unless `--overwrite` is passed.
   - Flags `"upscaled": true` whenever the source artwork was smaller than a requested output size (surface that warning to the user!).
4. **Self-test:**
   ```bash
   python3 <skill-dir>/scripts/asset_pack.py --selftest
   ```

## Notes

- macOS-first via built-in `sips` (zero `pip` or Homebrew dependencies).
- Code is MIT-licensed. Runs locally with zero network calls.
