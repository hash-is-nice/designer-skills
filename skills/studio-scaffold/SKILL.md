---
name: studio-scaffold
description: Creates a clean, versioned design project folder structure (brand, print, web or motion templates with V1 working folder, links, print-ready and web-ready exports) and safely bumps version folders (V1 -> V2 -> V3) without overwriting older work. Use when asked to scaffold a new design project folder, set up a print/brand/web/motion job directory, or create the next version folder (V2, V3).
---

# Studio Scaffold

Spin up a tidy, versioned design project folder tree in one command and safely add `V2`, `V3`, etc. folders without ever touching earlier versions.

## Script path rule

Always resolve `scripts/studio_scaffold.py` **relative to this `SKILL.md` file's own directory**, never assume the current working directory (`cwd`).

Requires Python 3.8+ (standard library only, zero `pip` installs).

## Runbook for agents

Prefer `--json` when verifying created paths programmatically.

1. **List available templates (`brand`, `print`, `web`, `motion`):**
   ```bash
   python3 <skill-dir>/scripts/studio_scaffold.py --list-templates --json
   ```
2. **Scaffold a new project (preview first with `--dry-run` if unsure):**
   ```bash
   python3 <skill-dir>/scripts/studio_scaffold.py "Summer Menu Refresh" --dir /path/to/projects --template print --date-prefix --json
   ```
3. **Create the next version folder (`V2`, `V3`, ...) safely (optionally copying from `V1`):**
   ```bash
   python3 <skill-dir>/scripts/studio_scaffold.py --bump /path/to/projects/summer-menu-refresh --copy-from V1 --json
   ```
   - Never deletes or overwrites existing files.
   - Refuses to scaffold into a non-empty folder unless `--merge` is explicitly passed.
4. **Self-test:**
   ```bash
   python3 <skill-dir>/scripts/studio_scaffold.py --selftest
   ```

## Notes

- Everything runs locally with zero network calls. Code is MIT-licensed.
