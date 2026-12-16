# adobe-font-finder

Adobe Creative Cloud hides synced fonts inside CoreSync with dot-prefixed numeric filenames like `.14032.otf`. This script finds the fonts installed for non-Adobe apps (`installState=OS` in `.r/`), matches those numeric IDs back to real family and weight names via `entitlements.xml` (with a pure-Python OpenType `name` table fallback), and copies named `.otf` or `.ttf` files into a folder you pick.

It runs on Python 3.8+ with no extra packages, never writes inside Adobe's folders, and drops an `export-manifest.json` beside exported fonts so `font-specimen` can read them straight away.

## Why you would want the raw file

* Non-Adobe apps that ask for a real font file path or ignore Creative Cloud fonts (Blender 3D type, Figma local font helpers, DaVinci Resolve, Cavalry, TouchDesigner, Keynote).
* Scripts and local prototypes (`opentype.js`, Python Pillow, `fonttools`).
* Checking variable axes, kerning or OpenType features in FontGoggles or Wakamai Fondue.
* Seeing which weights are genuinely synced on disk before working offline.

## Usage

```bash
# List all synced OS-installed Adobe Fonts
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --list

# Search by family, weight, PostScript name or ID (multi-word AND search)
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --search "aktiv regular"

# JSON output for scripts and AI agents
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --json

# Copy matching fonts to a folder with readable names + export-manifest.json
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --export "aktiv grotesk regular" --out /tmp/font-test/

# Replace existing exported files
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --export "aktiv grotesk regular" --out /tmp/font-test/ --overwrite

# Point at a custom livetype folder (repeatable)
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --roots "/path/to/livetype" --list

# Run the built-in self-test against the bundled OFL fixtures (no Adobe install needed)
python3 skills/adobe-font-finder/scripts/find_adobe_fonts.py --selftest
```

### How filenames and formats work

Adobe labels every file in `.r/` `.otf` even when the binary inside holds TrueType outlines (`\x00\x01\x00\x00`). Rather than trusting Adobe's filename, the script reads the file's magic bytes (`OTTO` for `.otf`, `\x00\x01\x00\x00` or `true` for `.ttf`, `ttcf` for `.ttc`) and names exported files `<Family>-<variationName>.<ext>` (falling back to PostScript name, then ID). Duplicates in the same batch get `-2`, `-3` suffixes, and re-running without `--overwrite` stops before touching existing files. It also refuses any `--out` path inside a detected CoreSync folder.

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

## Platform notes

* **macOS:** Tested on current Creative Cloud (`~/Library/Application Support/Adobe/CoreSync/plugins/livetype/`, with `/Library/...` as fallback).
* **Windows (best effort):** Candidate paths (`%APPDATA%`, `%LOCALAPPDATA%`, `C:\ProgramData\...`, legacy `Common Files`) are wired in but untested on Windows. Use `--roots` if yours lives somewhere else.
* **Out of scope in V1:** Scanning `.w/` (CC-only cached fonts) via `--include-cc` is left for a later version.

## Git safety warning

A committed font binary stays in git history forever, even after `git rm`. Never commit exported Adobe font files into a repo. Keep `.gitignore` blocking `*.otf`, `*.ttf`, `*.ttc`, `*.woff` and `*.woff2`.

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
