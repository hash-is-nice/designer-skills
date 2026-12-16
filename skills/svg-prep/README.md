# svg-prep

Clean messy Illustrator and Figma SVG exports for web and audit them before importing into Blender for 3D extrusion.

- Zero dependencies (Python 3.8+ standard library only)
- Strips Illustrator/Inkscape/Figma metadata, XML comments and empty groups
- Synthesises missing `viewBox` from numeric `width`/`height` and optionally converts fills/strokes to `currentColor`
- Blender audit mode flags live `<text>`, open paths missing `Z`, unexpanded strokes, embedded rasters and unsupported effects
- Strictly non-destructive (never edits the input file in place)

## Usage

```bash
# Clean an icon for web (currentColor + responsive viewBox)
python3 skills/svg-prep/scripts/svg_prep.py icon.svg --out icon-clean.svg --current-color --responsive

# Audit a logo before Blender 3D extrusion
python3 skills/svg-prep/scripts/svg_prep.py logo.svg --blender --audit

# Run built-in self-test
python3 skills/svg-prep/scripts/svg_prep.py --selftest
```

## Licence

MIT-licensed (see repository `LICENSE`). Runs completely locally with no network calls.
