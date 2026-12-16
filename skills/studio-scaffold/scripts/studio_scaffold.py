#!/usr/bin/env python3
"""Spin up a clean, versioned design project folder structure (V1, V2, links,
print-ready, web-ready) and safely bump version folders without overwriting.

Python 3.8+ standard library only. Strictly non-destructive.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

EXIT_OK = 0
EXIT_ERROR = 1

TEMPLATES: Dict[str, Dict[str, Any]] = {
    "brand": {
        "working_dir": "03-working",
        "folders": [
            "01-brief",
            "02-references",
            "03-working/V1",
            "04-assets/fonts",
            "04-assets/links",
            "04-assets/swatches",
            "05-exports/review",
            "05-exports/print-ready",
            "05-exports/web-ready",
        ],
    },
    "print": {
        "working_dir": "03-working",
        "folders": [
            "01-brief",
            "02-copy-and-links",
            "03-working/V1",
            "04-proofs",
            "05-print-ready",
        ],
    },
    "web": {
        "working_dir": "03-design",
        "folders": [
            "01-brief",
            "02-brand-assets",
            "03-design/V1",
            "04-exports/web-ready",
            "04-exports/og-and-favicons",
        ],
    },
    "motion": {
        "working_dir": "03-project",
        "folders": [
            "01-brief",
            "02-assets/vectors",
            "02-assets/audio",
            "02-assets/fonts",
            "03-project/V1",
            "04-renders/review",
            "04-renders/final",
        ],
    },
}

SLUG_RE = re.compile(r"[^a-z0-9]+")
VERSION_RE = re.compile(r"^V(\d+)(?:$|[ \-_.])", re.I)


def slugify_project(name: str) -> str:
    normalised = unicodedata.normalize("NFKD", name.strip())
    ascii_only = normalised.encode("ascii", "ignore").decode("ascii").lower()
    slug = SLUG_RE.sub("-", ascii_only).strip("-")
    if not slug:
        raise ValueError(
            f"Project name '{name}' produces an empty folder slug after ASCII transliteration. "
            f"Use letters or numbers in the project name."
        )
    return slug


def scaffold_project(
    name: str,
    parent_dir: Path,
    template: str,
    date_prefix: bool = False,
    dry_run: bool = False,
    merge: bool = False,
    gitkeep: bool = False,
) -> Tuple[int, Dict[str, Any], Optional[str]]:
    tpl_key = template.strip().lower()
    if tpl_key not in TEMPLATES:
        return (EXIT_ERROR, {}, f"Unknown template '{template}'. Available: {', '.join(sorted(TEMPLATES))}.")

    today = datetime.date.today().isoformat()
    try:
        slug = slugify_project(name)
    except ValueError as exc:
        return (EXIT_ERROR, {}, str(exc))
    folder_name = f"{today}-{slug}" if date_prefix else slug
    project_root = parent_dir / folder_name

    if project_root.exists() and any(project_root.iterdir()) and not merge:
        return (
            EXIT_ERROR,
            {},
            f"Refusing to scaffold into non-empty folder '{project_root}'. Pass --merge to add missing folders safely.",
        )

    folders = TEMPLATES[tpl_key]["folders"]
    created_dirs: List[str] = []
    created_files: List[str] = []

    if not dry_run:
        project_root.mkdir(parents=True, exist_ok=True)
        for rel in folders:
            target = project_root / rel
            if not target.exists():
                target.mkdir(parents=True, exist_ok=True)
                created_dirs.append(rel)
            if gitkeep:
                gk = target / ".gitkeep"
                if not gk.exists():
                    gk.write_text("", encoding="utf-8")
                    created_files.append(f"{rel}/.gitkeep")

        readme = project_root / "README.md"
        if not readme.exists():
            readme.write_text(
                f"# {name.strip()}\n\n"
                f"- Created: {today}\n"
                f"- Template: `{tpl_key}`\n"
                f"- Working versions: `{TEMPLATES[tpl_key]['working_dir']}/V1`\n\n"
                f"## Version log\n\n"
                f"- `V1` ({today}): Initial project scaffold.\n",
                encoding="utf-8",
            )
            created_files.append("README.md")
    else:
        created_dirs = list(folders)
        created_files = ["README.md"] + ([f"{rel}/.gitkeep" for rel in folders] if gitkeep else [])

    result = {
        "action": "scaffold",
        "dry_run": dry_run,
        "project_name": name.strip(),
        "template": tpl_key,
        "root": str(project_root.resolve()),
        "created_dirs": created_dirs,
        "created_files": created_files,
    }
    return (EXIT_OK, result, None)


def bump_version(
    project_root: Path,
    dry_run: bool = False,
    copy_from: Optional[str] = None,
) -> Tuple[int, Dict[str, Any], Optional[str]]:
    if not project_root.is_dir():
        return (EXIT_ERROR, {}, f"Project folder not found: '{project_root}'.")

    working_candidates = [project_root / d for d in ("03-working", "03-design", "03-project")]
    working_dir = next((d for d in working_candidates if d.is_dir()), None)
    if working_dir is None:
        return (
            EXIT_ERROR,
            {},
            f"Could not find a working versions directory (03-working, 03-design or 03-project) inside '{project_root}'.",
        )

    highest = 0
    for child in working_dir.iterdir():
        if child.is_dir():
            m = VERSION_RE.match(child.name)
            if m:
                highest = max(highest, int(m.group(1)))

    next_ver = f"V{highest + 1}"
    next_dir = working_dir / next_ver
    if next_dir.exists():
        return (EXIT_ERROR, {}, f"Version folder '{next_dir}' already exists.")

    src_copy_dir: Optional[Path] = None
    if copy_from:
        src_copy_dir = working_dir / copy_from
        if not src_copy_dir.is_dir():
            return (EXIT_ERROR, {}, f"--copy-from folder not found: '{src_copy_dir}'.")

    if not dry_run:
        if src_copy_dir is not None:
            shutil.copytree(str(src_copy_dir), str(next_dir))
        else:
            next_dir.mkdir(parents=False, exist_ok=False)

    return (
        EXIT_OK,
        {
            "action": "bump",
            "dry_run": dry_run,
            "project_root": str(project_root.resolve()),
            "previous_version": f"V{highest}" if highest else None,
            "copied_from": copy_from,
            "new_version": next_ver,
            "path": str(next_dir.resolve()),
        },
        None,
    )


def run_selftest() -> int:
    with tempfile.TemporaryDirectory(prefix="studio-scaffold-selftest-") as tmp:
        base = Path(tmp)
        rc, res, err = scaffold_project("Café Crème Poster", base, template="print", date_prefix=False)
        if rc != EXIT_OK or err:
            print(f"Selftest failed: scaffold error: {err}", file=sys.stderr)
            return EXIT_ERROR

        proj = base / "cafe-creme-poster"
        if not (proj / "03-working" / "V1").is_dir() or not (proj / "05-print-ready").is_dir():
            print("Selftest failed: expected transliterated print folders missing.", file=sys.stderr)
            return EXIT_ERROR

        # Non-empty guard
        rc2, _, _ = scaffold_project("Café Crème Poster", base, template="print", merge=False)
        if rc2 == EXIT_OK:
            print("Selftest failed: non-empty folder guard failed.", file=sys.stderr)
            return EXIT_ERROR

        # Symbol-only name must fail cleanly instead of colliding on untitled-project
        rc_sym, _, _ = scaffold_project("!!!", base, template="print")
        if rc_sym == EXIT_OK:
            print("Selftest failed: symbol-only project name should be rejected.", file=sys.stderr)
            return EXIT_ERROR

        # Version bump V1 -> V2 with --copy-from V1
        (proj / "03-working" / "V1" / "notes.txt").write_text("v1 draft", encoding="utf-8")
        rc3, bres, berr = bump_version(proj, copy_from="V1")
        if (
            rc3 != EXIT_OK
            or berr
            or bres["new_version"] != "V2"
            or not (proj / "03-working" / "V2" / "notes.txt").is_file()
        ):
            print(f"Selftest failed: bump --copy-from V1 failed: {berr} {bres}", file=sys.stderr)
            return EXIT_ERROR

        # Version bump respects suffixed folder like 'V12 final' -> V13
        (proj / "03-working" / "V12 final").mkdir()
        rc4, bres4, berr4 = bump_version(proj)
        if rc4 != EXIT_OK or berr4 or bres4["new_version"] != "V13":
            print(f"Selftest failed: V12 final -> V13 bump failed: {berr4} {bres4}", file=sys.stderr)
            return EXIT_ERROR

    print("Selftest passed: accent transliteration, non-empty guard, --copy-from V1 & V12 final -> V13 verified.")
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a clean versioned design project folder structure or bump V1 -> V2 safely."
    )
    parser.add_argument("name", nargs="?", help="Project name (e.g. 'Summer Menu Refresh').")
    parser.add_argument("--dir", default=".", metavar="PARENT", help="Parent folder where project directory is created (default: cwd).")
    parser.add_argument("--template", default="brand", choices=sorted(TEMPLATES.keys()), help="Project template (default: brand).")
    parser.add_argument("--date-prefix", action="store_true", help="Prefix project folder with YYYY-MM-DD.")
    parser.add_argument("--merge", action="store_true", help="Allow adding missing folders into an existing directory.")
    parser.add_argument("--gitkeep", action="store_true", help="Add empty .gitkeep files inside created folders.")
    parser.add_argument("--bump", metavar="PROJECT_DIR", help="Create the next version folder (e.g. V2) in an existing project.")
    parser.add_argument("--copy-from", metavar="VER", help="Optional existing version folder (e.g. V1) to copy into the new bumped version.")
    parser.add_argument("--dry-run", action="store_true", help="Preview folders without creating anything on disk.")
    parser.add_argument("--list-templates", action="store_true", help="List available project templates.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    parser.add_argument("--selftest", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()

    if args.list_templates:
        if args.json:
            print(json.dumps(TEMPLATES, indent=2))
        else:
            for k, v in TEMPLATES.items():
                print(f"{k}: {', '.join(v['folders'])}")
        return EXIT_OK

    if args.bump:
        rc, res, err = bump_version(
            Path(args.bump).expanduser(),
            dry_run=args.dry_run,
            copy_from=args.copy_from,
        )
        if rc != EXIT_OK:
            print(f"Error: {err}", file=sys.stderr)
            return rc
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            prefix = "[dry-run] Would create" if args.dry_run else "Created"
            print(f"{prefix} {res['new_version']} at {res['path']}")
        return EXIT_OK

    if not args.name:
        print("Error: supply a project name or --bump <project-dir>.", file=sys.stderr)
        return EXIT_ERROR

    rc, res, err = scaffold_project(
        args.name,
        Path(args.dir).expanduser(),
        template=args.template,
        date_prefix=args.date_prefix,
        dry_run=args.dry_run,
        merge=args.merge,
        gitkeep=args.gitkeep,
    )
    if rc != EXIT_OK:
        print(f"Error: {err}", file=sys.stderr)
        return rc

    if args.json:
        print(json.dumps(res, indent=2))
    else:
        prefix = "[dry-run] Would scaffold" if args.dry_run else "Scaffolded"
        print(f"{prefix} '{res['project_name']}' ({res['template']}) at {res['root']}:")
        for d in res["created_dirs"]:
            print(f"  + {d}/")
    return EXIT_OK


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(EXIT_ERROR)
