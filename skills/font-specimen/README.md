# font-specimen

Inspect local font files (`.otf`, `.ttf`, `.ttc`) or an `export-manifest.json` from `adobe-font-finder` and generate a standalone interactive HTML type specimen sheet.

- Zero dependencies (Python 3.8+ standard library only)
- Chains directly with `adobe-font-finder`'s `export-manifest.json`
- Parses OpenType `name`, `head`, `maxp`, `OS/2`, `fvar` (variable axes), `GSUB`/`GPOS` (OpenType features) and `cmap` (script coverage) tables
- Outputs a local dark/light HTML specimen with live type tester, size/tracking sliders, variable axis sliders and clickable OpenType feature toggles (links font files by relative path by default, or pass `--embed` for a single base64-embedded HTML file)

## Usage

```bash
# Chain straight from adobe-font-finder
python3 skills/font-specimen/scripts/font_specimen.py \
  --manifest /tmp/font-test/export-manifest.json \
  --out /tmp/font-test/specimen.html

# Inspect any folder of local fonts as JSON
python3 skills/font-specimen/scripts/font_specimen.py /path/to/fonts --inspect --json

# Run built-in self-test
python3 skills/font-specimen/scripts/font_specimen.py --selftest
```

## Licence

Code is MIT-licensed (see repository `LICENSE`). Local font files remain governed by their own licences and are never copied or uploaded by this skill.
