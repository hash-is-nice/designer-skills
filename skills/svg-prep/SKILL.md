---
name: svg-prep
description: Cleans Illustrator and Figma SVG exports (strips editor metadata, synthesises missing viewBox, swaps fills/strokes to currentColor for web icons, removes hardcoded width/height) and audits SVGs for Blender 3D extrusion readiness (live text, open paths, unexpanded strokes, ignored masks/gradients). Use when asked to clean an SVG, prep icons for web/currentColor, fix SVG viewBox, or check an SVG before importing into Blender.
---

# SVG Prep

Clean exported SVGs from Illustrator, Figma or Inkscape for web use and audit them for Blender 3D extrusion pitfalls, using pure Python with zero dependencies.

## Script path rule

Always resolve `scripts/svg_prep.py` **relative to this `SKILL.md` file's own directory**, never assume the current working directory (`cwd`).

Requires Python 3.8+ (standard library only, zero `pip` installs).

## Runbook for agents

Prefer `--json` when reading audit results programmatically.

1. **Clean an SVG for a responsive monochrome web icon:**
   ```bash
   python3 <skill-dir>/scripts/svg_prep.py /path/to/icon.svg --out /path/to/icon-clean.svg --current-color --responsive --json
   ```
2. **Audit an SVG before importing into Blender for 3D extrusion:**
   ```bash
   python3 <skill-dir>/scripts/svg_prep.py /path/to/logo.svg --blender --audit --json
   ```
   - Flags live `<text>` (FAIL), open `<path>` subpaths without `Z` and open `<line>`/`<polyline>` elements (WARN), unexpanded strokes (WARN), embedded rasters (FAIL), and masks/clips/gradients ignored by Blender.
   - Exits with code `4` on audit `FAIL` (useful for CI/scripts) and `0` on `PASS`/`WARN`.
3. **Clean and audit in one pass:**
   ```bash
   python3 <skill-dir>/scripts/svg_prep.py /path/to/logo.svg --blender --out /path/to/logo-clean.svg --json
   ```
   - Never modifies the source SVG in place (refuses if `--out` matches input).
   - Refuses to overwrite an existing `--out` file unless `--overwrite` is passed.
4. **Self-test:**
   ```bash
   python3 <skill-dir>/scripts/svg_prep.py --selftest
   ```

## Notes

- Everything runs locally with zero network calls. Code is MIT-licensed.
