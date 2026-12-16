# brand-tokens

Convert a hex colour list, JSON palette or image into WCAG 2.1 contrast checks, CSS variables, Tailwind tokens, a real Adobe Swatch Exchange (`.ase`) swatch file and a local HTML preview sheet.

- Zero `pip` dependencies (Python 3.8+ stdlib; uses macOS `sips` for non-PNG image inputs)
- Pure-Python Adobe Swatch Exchange (`ASEF` v1.0) writer ready for Illustrator, InDesign and Photoshop
- Full WCAG 2.1 contrast matrix (`AA-Large`, `AA`, `AAA`)

## Usage

```bash
# From named hex colours
python3 skills/brand-tokens/scripts/brand_tokens.py \
  --colors "ink=#0b0d0c,paper=#f5f6f4,signal=#3ddc84" \
  --out /tmp/brand-tokens-demo

# Extract 6 dominant colours from a PNG or JPEG
python3 skills/brand-tokens/scripts/brand_tokens.py \
  --from-image /path/to/artwork.png --count 6 --out /tmp/brand-tokens-demo

# Run built-in self-test
python3 skills/brand-tokens/scripts/brand_tokens.py --selftest
```

## Licence

MIT-licensed (see repository `LICENSE`). Runs completely locally with no network calls.
