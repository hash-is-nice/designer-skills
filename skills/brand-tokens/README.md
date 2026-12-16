# brand-tokens

Feed in hex codes, a flat or nested JSON palette (including Tailwind-style scales) or a logo image, and get back everything you usually end up building by hand: a WCAG 2.1 contrast table (`AA-Large`, `AA`, `AAA`), `tokens.css`, `tailwind-colors.json`, an HTML swatch preview, and a real binary Adobe Swatch Exchange (`palette.ase`) file you can load straight into Illustrator, InDesign or Photoshop.

Runs on Python 3.8+ standard library. 8-bit PNG extraction works in pure Python; JPEG, WebP, HEIC and 16-bit PNGs use macOS `sips` automatically.

## Usage

```bash
# From named hex colours
python3 skills/brand-tokens/scripts/brand_tokens.py \
  --colors "ink=#0b0d0c,paper=#f5f6f4,signal=#3ddc84" \
  --out /tmp/brand-tokens-demo

# Pull 6 dominant colours from a logo or artwork image
python3 skills/brand-tokens/scripts/brand_tokens.py \
  --from-image /path/to/artwork.png --count 6 --out /tmp/brand-tokens-demo

# From a flat or nested Tailwind-style JSON palette
python3 skills/brand-tokens/scripts/brand_tokens.py \
  --palette palette.json --out /tmp/brand-tokens-demo

# Self-test
python3 skills/brand-tokens/scripts/brand_tokens.py --selftest
```

## Licence

MIT (see `LICENSE`). Runs locally with no network calls.
