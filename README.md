# designer-skills

AI agent skills (`SKILL.md` format) for graphic designers. Every skill runs locally in Python with no `pip` installs, no accounts and no files leaving your machine.

I built these for the repetitive studio jobs that normally eat half an hour, like digging Adobe Fonts out of Creative Cloud for Blender, checking a PDF for stray RGB before it goes to print, or cropping one piece of artwork into eleven social sizes.

## Skills

| Skill | What it does | Needs | Status |
|---|---|---|---|
| [`adobe-font-finder`](skills/adobe-font-finder/) | Finds synced Adobe Creative Cloud fonts on disk (`installState=OS`, the ones non-Adobe apps can use), maps hidden numeric IDs to real names and copies `.otf`/`.ttf` files with an `export-manifest.json`. | Python 3.8+ stdlib | Ready (macOS tested; Windows best effort) |
| [`font-specimen`](skills/font-specimen/) | Reads local fonts or `adobe-font-finder`'s manifest, pulls OpenType metadata (`fvar`, `GSUB`/`GPOS`, `cmap`) and builds a local HTML type specimen page (linked by default, or `--embed` for a single file). | Python 3.8+ stdlib | Ready |
| [`brand-tokens`](skills/brand-tokens/) | Takes hex codes, JSON palettes or an image and outputs WCAG 2.1 contrast pairs, CSS variables, Tailwind tokens, an Adobe Swatch Exchange (`.ase`) file and a local HTML preview. | Python 3.8+ stdlib (`sips` on macOS for non-PNG / 16-bit images) | Ready |
| [`svg-prep`](skills/svg-prep/) | Strips Illustrator, Figma and Inkscape clutter from SVGs, fixes missing `viewBox`, swaps fills/strokes and `<style>` rules to `currentColor`, and audits files before Blender 3D extrusion (exits `4` on `FAIL`). | Python 3.8+ stdlib | Ready |
| [`print-preflight`](skills/print-preflight/) | Checks PDFs before print for bleed (3 mm default), CMYK vs RGB, spot inks, image DPI (300 DPI default), embedded fonts and overprint settings (exits `4` on `FAIL`). | Python 3.8+ stdlib | Ready |
| [`asset-pack`](skills/asset-pack/) | Crops and resizes one master image into favicon packs (with multi-size `favicon.ico`), social cards (OG, X, Instagram, TikTok/Reels), web widths or custom dimensions without stretching aspect ratios. | Python 3.8+ stdlib + macOS `sips` | Ready (macOS) |
| [`image-optim`](skills/image-optim/) | Converts PNG, JPEG, TIFF and PSD exports to WebP, JPEG or AVIF, strips EXIF/XMP while keeping ICC colour profiles by default, and dials quality down to fit under `--max-kb`. | Python 3.8+ stdlib + `cwebp` / macOS `sips` | Ready (macOS-first) |
| [`studio-scaffold`](skills/studio-scaffold/) | Sets up versioned project folders (`brand`, `print`, `web`, `motion`) with a `V1` working folder and bumps safely to `V2`, `V3` and beyond (with optional `--copy-from`). | Python 3.8+ stdlib | Ready |

## Install

### Using the skills CLI

```bash
npx skills add hash-is-nice/designer-skills
```

### Manual install on macOS (Claude Code, Antigravity and others)

Claude Code looks in `~/.claude/skills/` rather than `~/.agents/skills/`. Copy the skills into `~/.agents/skills/` and symlink them into `~/.claude/skills/` so both pick them up:

```bash
mkdir -p ~/.agents/skills ~/.claude/skills
for s in skills/*/; do
  name=$(basename "$s")
  cp -R "$s" ~/.agents/skills/"$name"
  ln -sfn ~/.agents/skills/"$name" ~/.claude/skills/"$name"
done
```

## Platform notes

* **macOS:** Tested on macOS with Creative Cloud current on Python 3.9 and 3.15. Written to Python 3.8+ standard library syntax with no `pip` installs, 3.8 syntax-checked and tested on Python 3.12, 3.13 and macOS in CI.
* **Windows (best effort):** `adobe-font-finder` includes candidate Windows Creative Cloud paths, though I have not tested them on a Windows machine yet. Pass `--roots <path>` if your install lives somewhere else. `asset-pack` and `image-optim`'s `sips` steps (JPEG, PSD, TIFF and `--max-width`) are macOS-first.

## Git safety note

A committed font file stays in git history forever, even after `git rm`. The `.gitignore` here blocks font binaries across the repo and only lets through the two tiny synthetic SIL OFL 1.1 test fixtures under `skills/adobe-font-finder/tests/fixtures/`.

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
