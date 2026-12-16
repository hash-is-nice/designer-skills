# designer-skills

A public collection of open-source AI agent skills (`SKILL.md` format) built for graphic designers, solving real studio headaches with zero-bloat local scripts.

## Available skills

| Skill | What it does | Dependencies | Status |
|---|---|---|---|
| [`adobe-font-finder`](skills/adobe-font-finder/) | Finds synced Adobe Creative Cloud fonts (`installState=OS`, the fonts that actually work in non-Adobe apps right now), maps hidden numeric IDs to real family/weight names, and copies clean `.otf`/`.ttf` files with an `export-manifest.json`. | Python 3.8+ stdlib | Ready (macOS verified; Windows best effort) |
| [`font-specimen`](skills/font-specimen/) | Consumes `adobe-font-finder`'s `export-manifest.json` or any local font folder, inspects OpenType metadata (`fvar`, `GSUB`/`GPOS`, `cmap`), and builds an interactive local HTML specimen sheet (relative links by default, or `--embed` for a single portable file). | Python 3.8+ stdlib | Ready |
| [`brand-tokens`](skills/brand-tokens/) | Turns hex lists, flat or nested JSON palettes or an image into WCAG 2.1 contrast pairs, CSS custom properties, Tailwind colour tokens, a binary Adobe Swatch Exchange (`.ase`) file and a local HTML preview. | Python 3.8+ stdlib (+ macOS `sips` for non-PNG / 16-bit images) | Ready |
| [`svg-prep`](skills/svg-prep/) | Cleans messy Illustrator and Figma SVGs (editor cruft, `viewBox`, `currentColor` incl. `<style>` rules, reference-safe `--strip-ids`, responsive mode) and audits SVGs for Blender 3D extrusion readiness (exits 4 on `FAIL`). | Python 3.8+ stdlib | Ready |
| [`print-preflight`](skills/print-preflight/) | Preflights PDFs before print: checks `TrimBox`/`BleedBox` (3 mm default), CMYK vs RGB, spot inks, image effective DPI (300 DPI default), font embedding and overprint flags (exits 4 on `FAIL`). | Python 3.8+ stdlib | Ready |
| [`asset-pack`](skills/asset-pack/) | Batch resizes and centre-crops master artwork into favicon packs (including multi-size `favicon.ico`), social sizes (OG, Instagram, TikTok/Reels), web widths or custom dimensions. | Python 3.8+ stdlib + macOS `sips` | Ready (macOS) |
| [`image-optim`](skills/image-optim/) | Batch converts heavy PNG/JPEG/TIFF/PSD exports to WebP, JPEG or AVIF, strips EXIF/XMP while preserving ICC profiles by default, and auto-tunes quality to hit a target KiB cap (`--max-kb`). | Python 3.8+ stdlib + `cwebp` / macOS `sips` | Ready (macOS-first) |
| [`studio-scaffold`](skills/studio-scaffold/) | Creates clean, versioned design project folder trees (`brand`, `print`, `web`, `motion`) with accent-safe slugs and safely bumps version folders (`V1` -> `V2` -> `V3`, optional `--copy-from`). | Python 3.8+ stdlib | Ready |

## Installing skills

### Community install

```bash
npx skills add hash-is-nice/designer-skills
```

### Manual local install (macOS, dual install for cross-agent support)

Claude Code scans `~/.claude/skills/` rather than `~/.agents/skills/`. To install all skills across Claude Code, Antigravity and other agents reading `~/.agents/skills/`:

```bash
mkdir -p ~/.agents/skills ~/.claude/skills
for s in skills/*/; do
  name=$(basename "$s")
  cp -R "$s" ~/.agents/skills/"$name"
  ln -sfn ~/.agents/skills/"$name" ~/.claude/skills/"$name"
done
```

## Platform notes

- **macOS:** Verified on macOS with Creative Cloud current on Python 3.9 and 3.15 (written to Python 3.8+ standard-library syntax, zero `pip` installs; 3.8 syntax-checked and tested on Python 3.12/3.13 and macOS in CI).
- **Windows (best effort):** Candidate Adobe paths in `adobe-font-finder` are wired in on a best-effort basis and remain unverified on Windows until tested on a Windows machine. Pass `--roots <path>` to point at any custom `livetype` directory. `asset-pack` and `image-optim`'s `sips` paths (JPEG/PSD/TIFF/`--max-width`) are macOS-first.

## Git safety warning

A committed font binary stays in git history forever, even after `git rm`. This repository's `.gitignore` blocks font binaries globally and only allows the tiny synthetic SIL OFL 1.1 test fixtures under `skills/*/tests/fixtures/`.

## Licence & legal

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
