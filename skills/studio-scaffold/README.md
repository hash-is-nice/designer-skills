# studio-scaffold

Create a clean, versioned design project folder tree in one command and safely bump version folders (`V1`, `V2`, `V3`) without overwriting earlier work.

- Zero dependencies (Python 3.8+ standard library only)
- Built-in templates: `brand`, `print`, `web`, `motion`
- Safe `--bump` command to create the next `V2`/`V3` folder automatically
- Strictly non-destructive (supports `--dry-run` and refuses non-empty folders unless `--merge` is passed)

## Usage

```bash
# Scaffold a print project with date prefix
python3 skills/studio-scaffold/scripts/studio_scaffold.py "Festival Poster" --dir ~/Desktop --template print --date-prefix

# Bump to V2 safely later
python3 skills/studio-scaffold/scripts/studio_scaffold.py --bump ~/Desktop/2026-12-15-festival-poster

# Run built-in self-test
python3 skills/studio-scaffold/scripts/studio_scaffold.py --selftest
```

## Licence

MIT-licensed (see repository `LICENSE`). Runs completely locally with no network calls.
