---
name: brand-tokens
description: Generates WCAG 2.1 contrast pairs, CSS custom properties, Tailwind colour tokens, an Adobe Swatch Exchange (.ase) binary file for Illustrator/InDesign/Photoshop, and a local HTML preview from hex codes, JSON palettes or an image. Use when asked to check brand colour contrast, generate CSS/Tailwind colour tokens, create an Adobe .ase swatch file, or extract a palette from a logo or image.
---

# Brand Tokens

Turn hex colour lists, JSON palettes or an image into WCAG 2.1 accessibility checks, CSS variables, Tailwind tokens, a real Adobe Swatch Exchange (`.ase`) file and a local HTML preview.

## Script path rule

Always resolve `scripts/brand_tokens.py` **relative to this `SKILL.md` file's own directory**, never assume the current working directory (`cwd`).

Requires Python 3.8+ (standard library only, zero `pip` installs; uses macOS built-in `sips` when extracting from non-PNG images).

## Runbook for agents

Prefer `--json` when reading contrast pairs programmatically.

1. **Generate tokens and Adobe `.ase` swatches from named hex colours:**
   ```bash
   python3 <skill-dir>/scripts/brand_tokens.py \
     --colors "ink=#0b0d0c,paper=#f5f6f4,signal=#3ddc84" \
     --out /path/to/tokens-out --json
   ```
2. **Extract a palette from an image (PNG natively, JPEG/WebP/TIFF via macOS `sips`):**
   ```bash
   python3 <skill-dir>/scripts/brand_tokens.py --from-image /path/to/logo.png --count 5 --out /path/to/tokens-out --json
   ```
3. **Check WCAG contrast only (no files written):**
   ```bash
   python3 <skill-dir>/scripts/brand_tokens.py --colors "bg=#0b0d0c,fg=#3ddc84" --json
   ```
   - Refuses to overwrite existing output files unless `--overwrite` is passed.
   - Outputs written to `--out`: `tokens.css`, `tailwind-colors.json`, `palette.ase`, `tokens.json`, `palette-preview.html`.
4. **Self-test:**
   ```bash
   python3 <skill-dir>/scripts/brand_tokens.py --selftest
   ```

## Notes

- Contrast ratios follow WCAG 2.1 relative luminance (`AA-Large >= 3.0`, `AA >= 4.5`, `AAA >= 7.0`).
- `.ase` files use Adobe Swatch Exchange v1.0 global RGB swatches and open directly in Illustrator, InDesign and Photoshop.
- Everything runs locally with zero network calls. Code is MIT-licensed.
