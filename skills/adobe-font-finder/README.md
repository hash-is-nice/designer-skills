# adobe-font-finder

Find the synced Adobe Fonts on your machine that actually work in non-Adobe apps right now (`installState=OS`), map Adobe's hidden dot-prefixed numeric IDs (like `.14032.otf`) back to real family and weight names, and copy clean `.otf`/`.ttf` files to a working folder.

- Zero dependencies (Python 3.8+ standard library only)
- Strictly read-only on Adobe's CoreSync folders
- Primary name lookup from `entitlements.xml`, with pure-Python OpenType `name` table fallback and magic-byte format detection
- Writes a stable `export-manifest.json` alongside exported fonts for downstream skills (such as `font-specimen`)

## Why designers need this

Adobe hides synced fonts inside Creative Cloud with numeric filenames. You still legitimately need the raw file path on your own machine for:

- Non-Adobe desktop apps (Blender 3D type, Figma local font helpers, DaVinci Resolve, Cavalry, TouchDesigner, Keynote)
- Creative coding and automation scripts (`opentype.js`, Python Pillow, `fonttools`, local dev builds)
- Font inspection and debugging (variable axes, glyph coverage, OpenType features in FontGoggles or Wakamai Fondue)
- Offline and preflight sanity checks (confirming which weights are actually synced locally)

## Usage

```bash
# List all synced OS-installed Adobe Fonts
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --list

# Search by family, weight, PostScript name or numeric ID
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --search "aktiv"

# Machine-readable JSON output (preferred for AI agents and scripts)
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --json

# Copy matching fonts to a folder with clean names + export-manifest.json
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --export "aktiv grotesk regular" --out /tmp/font-test/

# Replace existing exported files cleanly
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --export "aktiv grotesk regular" --out /tmp/font-test/ --overwrite

# Override the livetype root directory manually (repeatable)
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --roots "/path/to/livetype" --list

# Verify the parser without an Adobe installation using the bundled OFL fixtures
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --selftest
```

### Export filenames and format detection

Adobe names synced files `.14032.otf` even when the underlying binary contains TrueType outlines (`\x00\x01\x00\x00`). This script never trusts filenames: it inspects magic bytes (`OTTO` for `.otf`, `\x00\x01\x00\x00` or `true` for `.ttf`, `ttcf` for `.ttc`) and names exported files `<Family>-<variationName>.<ext>` (falling back to PostScript name, then numeric ID). Collisions within an export batch get `-2`, `-3` suffixes. Re-running without `--overwrite` refuses to clobber existing files.

### JSON output schema

```json
{
  "roots_found": ["/Users/.../CoreSync/plugins/livetype"],
  "fonts": [
    {
      "id": "14032",
      "family": "Aktiv Grotesk",
      "variation": "Regular",
      "full_name": "Aktiv Grotesk Regular",
      "postscript": "AktivGrotesk-Regular",
      "format": "ttf",
      "variable": false,
      "source_path": "/Users/.../.r/.14032.otf",
      "family_url": "https://fonts.adobe.com/fonts/aktiv-grotesk"
    }
  ]
}
```

## Platform support and roadmap

- **macOS:** Verified against current Creative Cloud (`~/Library/Application Support/Adobe/CoreSync/plugins/livetype/` and system `/Library/...` fallback).
- **Windows (best effort):** Candidate paths (`%APPDATA%`, `%LOCALAPPDATA%`, `C:\ProgramData\...`, legacy `Common Files`) are implemented as best effort and have not yet been verified on a Windows machine. Use `--roots` if your install differs.
- **Future flag (out of scope for V1):** `--include-cc` to inspect Adobe's `.w/` cache of CC-only fonts.

## Git safety warning

A committed font binary lives in git history forever, even after `git rm`. Never commit exported Adobe font files into any repository. Keep `.gitignore` blocking `*.otf`, `*.ttf`, `*.ttc`, `*.woff` and `*.woff2`.

## Adobe Fonts: licensing and disclaimer

The code in this repo is MIT-licensed (see LICENSE). The font files this skill
finds are **not** part of the repo and are **not** covered by the MIT licence —
they are governed by your Adobe Fonts subscription and Adobe's terms of use.

- The fonts are licensed for use in **your own creative work**. Delivering flat
  outputs to clients (PDFs, videos, mockups, images) is fine.
- The subscription generally does **not** cover: handing the raw font files to
  others, embedding fonts in apps or software, or self-hosting them as webfonts
  (Adobe's web embedding is a separate service). Check fonts.adobe.com for the
  current terms and device limits — do not quote numbers from memory.
- Copyright in each typeface stays with its foundry or designer; Adobe Fonts
  hosts many independent foundries as well as Adobe's own type.
- This skill only reads and copies files on your machine, and makes **no network
  calls** — no Adobe account, font or usage data leaves your computer.
- Adobe may change where fonts are stored or how they are packaged at any time.
  This skill is provided **AS IS**, without warranty — it may stop working after
  a Creative Cloud update.
- No font binaries are committed to this repo (see `.gitignore`); a committed
  font would live in git history forever, even after `git rm`.

Not affiliated with Adobe. Adobe, Creative Cloud, Adobe Fonts and Typekit are
trademarks of Adobe Inc. This summary is plain English, not legal advice.
