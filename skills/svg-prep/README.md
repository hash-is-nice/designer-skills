# svg-prep

Illustrator and Figma SVGs come out full of editor metadata, missing `viewBox` attributes and hard-coded colours buried in `.st0` style blocks. This script cleans them for web icons and checks whether a vector will behave properly when imported into Blender for 3D extrusion.

In clean mode it removes editor tags, XML comments, empty groups and leftover root attributes (`x="0px"`, `y="0px"`, `version`, `enable-background`), adds a missing `viewBox` from numeric width/height, swaps fills and strokes (including `<style>` rules, while leaving `<mask>` and `<clipPath>` alone) to `currentColor`, and only strips IDs that nothing references. In `--blender` audit mode it checks every path subpath individually for missing closepaths (`Z`), flags open `<line>`/`<polyline>` elements, live `<text>`, unexpanded strokes and raster images, and exits `4` on `FAIL`. It never overwrites your source SVG.

## Usage

```bash
# Clean an icon for web (currentColor + responsive viewBox)
python3 skills/svg-prep/scripts/svg_prep.py icon.svg --out icon-clean.svg --current-color --responsive

# Audit a logo before importing into Blender (exits 4 on FAIL)
python3 skills/svg-prep/scripts/svg_prep.py logo.svg --blender --audit

# Self-test
python3 skills/svg-prep/scripts/svg_prep.py --selftest
```

## Licence

MIT (see `LICENSE`). Pure Python 3.8+ standard library, local only.
