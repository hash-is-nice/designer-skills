---
name: adobe-font-finder
description: Finds Adobe Fonts (Creative Cloud) font files on this machine, maps Adobe's hidden numeric IDs to real family and weight names, and exports clean .otf/.ttf copies. Use when asked where Adobe fonts are stored, to find/search/export/sync Adobe fonts, which weights are synced locally, or when a non-Adobe app needs a real font file path.
---

# Adobe Font Finder

Locate synced Adobe Creative Cloud font files on this machine (`installState=OS` fonts in `.r/`, the ones that actually work in non-Adobe apps right now), map Adobe's dot-prefixed numeric IDs to real family and weight names, and copy requested fonts to a working folder with clean filenames.

## Script path rule

Always resolve `scripts/find_adobe_fonts.py` **relative to this `SKILL.md` file's own directory**, never assume the current working directory (`cwd`).

Requires Python 3.8+ (standard library only, zero `pip` installs).

## Runbook for agents

Prefer `--json` whenever reading results programmatically so you never parse human-formatted tables.

1. **List all synced OS-installed fonts (JSON):**
   ```bash
   python3 <skill-dir>/scripts/find_adobe_fonts.py --list --json
   ```
   Output schema:
   ```json
   {
     "roots_found": ["..."],
     "fonts": [
       {
         "id": "14032",
         "family": "Aktiv Grotesk",
         "variation": "Regular",
         "full_name": "Aktiv Grotesk Regular",
         "postscript": "AktivGrotesk-Regular",
         "format": "ttf",
         "variable": false,
         "source_path": ".../.r/.14032.otf",
         "family_url": "https://fonts.adobe.com/fonts/aktiv-grotesk"
       }
     ]
   }
   ```
2. **Search by family, style, PostScript name or ID:**
   ```bash
   python3 <skill-dir>/scripts/find_adobe_fonts.py --search "aktiv" --json
   ```
3. **Export clean copies to a working folder:**
   ```bash
   python3 <skill-dir>/scripts/find_adobe_fonts.py --export "aktiv grotesk regular" --out /path/to/working-dir --json
   ```
   - Names files `<Family>-<variationName>.<ext>` using format detected from magic bytes (`OTTO` -> `.otf`, TrueType -> `.ttf`), never trusting Adobe's filename extension.
   - Writes `export-manifest.json` alongside exported fonts for downstream tools (such as `font-specimen`).
   - Refuses to overwrite existing files unless `--overwrite` is passed.
   - Strictly read-only inside Adobe's CoreSync folder. Never move, edit or delete anything under `livetype/`.
4. **Custom roots or self-test:**
   - Pass `--roots <path>` (repeatable) if Creative Cloud stores fonts in a non-default location.
   - Run `--selftest` to verify the parser against the bundled OFL test fixtures with no Adobe installation needed.

## Edge cases and platform notes

- **Sandbox permissions (`EACCES` / `EPERM`, exit code 3):** macOS does not TCC-protect `~/Library/Application Support`, but agent sandboxes (Claude Code, Codex, Antigravity) often block reads outside the active workspace. If the script exits with code 3 and a permission diagnostic, tell the user plainly and ask to re-run with read access granted rather than failing silently.
- **No Creative Cloud roots found (exit code 2):** Tell the user Creative Cloud was not detected or no fonts are synced yet, and offer `--roots <path>` if they know a custom path.
- **Variable fonts:** If `"variable": true`, flag it clearly to the user and do not present a single weight name as exact.
- **Windows support (best effort):** Candidate Windows roots (`%APPDATA%`, `%LOCALAPPDATA%`, `ProgramData`, legacy `Common Files`) are implemented on a best-effort basis and have not yet been verified on Windows. Use `--roots` if needed.
- **CC-only fonts (`.w/`):** Scanning `.w/` (`--include-cc`) is intentionally out of scope for V1; this skill targets `.r/` (`installState=OS`).

## Licensing notice

Code: MIT. Font files: not MIT — they follow your Adobe Fonts subscription
(your own work and flat client deliverables are fine; raw-file handoff, app
embedding and self-hosted webfonts are not). Everything runs locally, no network
calls. No font binaries committed here. Not affiliated with Adobe; Adobe,
Creative Cloud and Adobe Fonts are trademarks of Adobe Inc. Provided AS IS —
Adobe may change paths or packaging at any time.
