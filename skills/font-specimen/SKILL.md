---
name: font-specimen
description: Inspects local .otf/.ttf font files or an adobe-font-finder export-manifest.json and builds a clean, interactive local HTML type specimen sheet (size ramp, variable axes sliders, OpenType feature toggles, glyph grid, script coverage). Use when asked to preview local fonts, make a type specimen, inspect font weights, variable axes, OpenType features or glyph coverage.
---

# Font Specimen

Inspect local OpenType and TrueType font files (or consume an `export-manifest.json` from `adobe-font-finder`) and generate a standalone interactive HTML specimen sheet locally with zero external dependencies.

## Script path rule

Always resolve `scripts/font_specimen.py` **relative to this `SKILL.md` file's own directory**, never assume the current working directory (`cwd`).

Requires Python 3.8+ (standard library only, zero `pip` installs).

## Runbook for agents

Prefer `--json` when reading font metadata programmatically.

1. **Chain from `adobe-font-finder` (`export-manifest.json`):**
   ```bash
   python3 <skill-dir>/scripts/font_specimen.py --manifest /path/to/export-manifest.json --out /path/to/specimen.html --json
   ```
2. **Inspect any folder or font files directly (metadata only):**
   ```bash
   python3 <skill-dir>/scripts/font_specimen.py /path/to/fonts/ --inspect --json
   ```
3. **Generate an HTML specimen sheet from local fonts:**
   ```bash
   python3 <skill-dir>/scripts/font_specimen.py /path/to/fonts/ --out /path/to/specimen.html --title "Brand Type Specimen"
   ```
   - Refuses to overwrite an existing HTML file unless `--overwrite` is passed.
   - Strictly read-only on source font files.
   - Makes zero network calls. By default the generated HTML links to local font files via relative `@font-face` paths (keep the HTML alongside the font folder, or pass `--embed` to base64-embed fonts into a single portable HTML file).
4. **Self-test:**
   ```bash
   python3 <skill-dir>/scripts/font_specimen.py --selftest
   ```

## Notes

- Parses `name`, `head`, `maxp`, `OS/2`, `fvar`, `GSUB`, `GPOS` and `cmap` tables directly in pure Python.
- If a font is variable (`fvar` present), interactive axis sliders are automatically added to the specimen card.
- Code is MIT-licensed. Font files inspected on disk remain governed by their own licences and are never copied or uploaded by this skill.
