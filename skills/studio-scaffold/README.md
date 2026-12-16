# studio-scaffold

Sets up a versioned design project folder (`brand`, `print`, `web` or `motion`) in one command, complete with brief, references, links, `V1` working folder and export folders. Later on, `--bump` creates `V2`, `V3` and so on without touching earlier versions, and `--copy-from V1` brings your working files forward into the new version folder.

Runs on Python 3.8+ standard library, transliterates accented project names cleanly (`Café Crème` becomes `cafe-creme`), supports `--dry-run`, and refuses to write into a non-empty folder unless you pass `--merge`.

## Usage

```bash
# Set up a print job folder with today's date prefix
python3 skills/studio-scaffold/scripts/studio_scaffold.py "Festival Poster" --dir ~/Desktop --template print --date-prefix

# Create V2 and copy working files from V1
python3 skills/studio-scaffold/scripts/studio_scaffold.py --bump ~/Desktop/2026-12-15-festival-poster --copy-from V1

# Self-test
python3 skills/studio-scaffold/scripts/studio_scaffold.py --selftest
```

## Licence

MIT (see `LICENSE`). Runs locally with no network calls.
