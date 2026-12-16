# font-specimen

Point this at a folder of `.otf`/`.ttf`/`.ttc` files or an `export-manifest.json` from `adobe-font-finder` and it builds a local HTML type specimen page you can open straight in your browser.

It reads OpenType tables (`name`, `head`, `maxp`, `OS/2`, `fvar`, `GSUB`, `GPOS` and `cmap`) in pure Python with no third-party installs, giving you weight class, glyph counts, script coverage, interactive variable axis sliders and clickable OpenType feature toggles (`liga`, `smcp`, `tnum`, `ss01` and so on). By default the HTML links to your local font files by relative path, so keep it beside the font folder. Pass `--embed` if you want fonts base64-encoded into one portable HTML file.

## Usage

```bash
# Chain straight off adobe-font-finder
python3 skills/font-specimen/scripts/font_specimen.py \
  --manifest /tmp/font-test/export-manifest.json \
  --out /tmp/font-test/specimen.html

# Embed fonts into one portable HTML file
python3 skills/font-specimen/scripts/font_specimen.py /path/to/fonts --out specimen.html --embed

# Inspect metadata as JSON without writing HTML
python3 skills/font-specimen/scripts/font_specimen.py /path/to/fonts --inspect --json

# Self-test
python3 skills/font-specimen/scripts/font_specimen.py --selftest
```

## Licence

MIT for the code (see `LICENSE`). Any font files you inspect stay governed by their own licences and never leave your machine.
