#!/usr/bin/env python3
"""Locate, inspect and cleanly copy synced Adobe Creative Cloud font files.

Python 3.8+ standard library only. Strictly read-only on Adobe CoreSync folders.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import errno
import io
import json
import os
import platform
import re
import shutil
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_NO_ROOTS = 2
EXIT_PERMISSION = 3

IGNORED_FILENAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
FONT_EXTENSIONS = {"otf": ".otf", "ttf": ".ttf", "ttc": ".ttc", "woff2": ".woff2", "woff": ".woff"}
UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
WHITESPACE_RE = re.compile(r"\s+")


class PermissionDiagnosticError(Exception):
    """Raised when a target directory cannot be read due to permissions."""


def candidate_roots() -> List[Path]:
    """Return platform-appropriate candidate livetype root directories."""
    system = platform.system().lower()
    roots: List[Path] = []
    if system == "darwin":
        roots.append(
            Path.home()
            / "Library"
            / "Application Support"
            / "Adobe"
            / "CoreSync"
            / "plugins"
            / "livetype"
        )
        roots.append(
            Path("/Library/Application Support/Adobe/CoreSync/plugins/livetype")
        )
    elif system == "windows":
        appdata = os.environ.get("APPDATA")
        localappdata = os.environ.get("LOCALAPPDATA")
        if appdata:
            roots.append(
                Path(appdata) / "Adobe" / "CoreSync" / "plugins" / "livetype"
            )
        if localappdata:
            roots.append(
                Path(localappdata) / "Adobe" / "CoreSync" / "plugins" / "livetype"
            )
        roots.append(Path("C:/ProgramData/Adobe/CoreSync/plugins/livetype"))
        roots.append(Path("C:/Program Files (x86)/Common Files/Adobe/LiveType"))
    else:
        roots.append(
            Path.home()
            / "Library"
            / "Application Support"
            / "Adobe"
            / "CoreSync"
            / "plugins"
            / "livetype"
        )
    return roots


def extract_font_id(path: Path) -> str:
    """Extract the numeric Adobe font ID from filenames like '.14032.otf' or '14032'."""
    name = path.name.lstrip(".")
    if "." in name:
        return name.rsplit(".", 1)[0]
    return name


def detect_format_from_magic(header: bytes) -> Tuple[str, bool, bool]:
    """Detect font format from magic bytes.

    Returns (format_name, is_sfnt_readable, is_collection).
    """
    if len(header) < 4:
        return ("encrypted/unknown", False, False)
    magic = header[:4]
    if magic == b"OTTO":
        return ("otf", True, False)
    if magic in (b"\x00\x01\x00\x00", b"true"):
        return ("ttf", True, False)
    if magic == b"ttcf":
        return ("ttc", True, True)
    if magic == b"wOF2":
        return ("woff2", False, False)
    if magic == b"wOFF":
        return ("woff", False, False)
    return ("encrypted/unknown", False, False)


def _decode_name_record(platform_id: int, encoding_id: int, raw: bytes) -> Optional[str]:
    try:
        if platform_id in (0, 3):
            text = raw.decode("utf-16-be", errors="replace")
        elif platform_id == 1:
            if encoding_id == 0:
                text = raw.decode("mac_roman", errors="replace")
            else:
                text = raw.decode("latin-1", errors="replace")
        else:
            text = raw.decode("utf-8", errors="replace")
    except Exception:
        return None
    cleaned = text.replace("\x00", "").strip()
    return cleaned or None


def _name_priority(platform_id: int, encoding_id: int, language_id: int) -> int:
    """Higher number means higher preference."""
    if platform_id == 3 and encoding_id in (1, 10) and language_id == 0x0409:
        return 100
    if platform_id == 3 and encoding_id in (1, 10):
        return 80
    if platform_id == 3:
        return 70
    if platform_id == 0:
        return 60
    if platform_id == 1 and encoding_id == 0 and language_id == 0:
        return 50
    if platform_id == 1:
        return 30
    return 10


def parse_sfnt_metadata(path: Path) -> Dict[str, Any]:
    """Inspect magic bytes, table directory (fvar), and OpenType name table."""
    result: Dict[str, Any] = {
        "format": "encrypted/unknown",
        "is_collection": False,
        "has_fvar": False,
        "name_unavailable": False,
        "family": None,
        "subfamily": None,
        "typographic_family": None,
        "typographic_subfamily": None,
        "full_name": None,
        "postscript": None,
    }

    with path.open("rb") as fh:
        head = fh.read(512)
        fmt, readable, is_ttc = detect_format_from_magic(head)
        result["format"] = fmt
        result["is_collection"] = is_ttc

        if fmt == "woff2":
            result["name_unavailable"] = True
            return result
        if not readable:
            return result

        sfnt_offset = 0
        if is_ttc:
            if len(head) < 16:
                return result
            _tag, _maj, _min, num_fonts = struct.unpack_from(">4sHHI", head, 0)
            if num_fonts < 1:
                return result
            sfnt_offset = struct.unpack_from(">I", head, 12)[0]
            fh.seek(sfnt_offset)
            head = fh.read(512)

        if len(head) < 12:
            return result

        _sfnt_ver, num_tables, _sr, _es, _rs = struct.unpack_from(">4sHHHH", head, 0)
        dir_end = 12 + num_tables * 16
        if dir_end > len(head):
            fh.seek(sfnt_offset)
            head = fh.read(dir_end)
            if len(head) < dir_end:
                return result

        name_table_loc: Optional[Tuple[int, int]] = None
        for idx in range(num_tables):
            rec_off = 12 + idx * 16
            tag, _checksum, tbl_offset, tbl_length = struct.unpack_from(">4sIII", head, rec_off)
            if tag == b"fvar":
                result["has_fvar"] = True
            elif tag == b"name":
                name_table_loc = (tbl_offset, tbl_length)

        if not name_table_loc:
            return result

        name_offset, name_length = name_table_loc
        if name_length < 6 or name_length > 16 * 1024 * 1024:
            return result

        fh.seek(name_offset)
        name_data = fh.read(name_length)
        if len(name_data) < 6:
            return result

        _fmt_id, count, string_offset = struct.unpack_from(">HHH", name_data, 0)
        target_ids = {1, 2, 4, 6, 16, 17}
        best: Dict[int, Tuple[int, str]] = {}

        for idx in range(count):
            rec_pos = 6 + idx * 12
            if rec_pos + 12 > len(name_data):
                break
            plat_id, enc_id, lang_id, name_id, length, str_rel_off = struct.unpack_from(
                ">HHHHHH", name_data, rec_pos
            )
            if name_id not in target_ids:
                continue
            start = string_offset + str_rel_off
            end = start + length
            if end > len(name_data) or length == 0:
                continue
            prio = _name_priority(plat_id, enc_id, lang_id)
            prev = best.get(name_id)
            if prev is not None and prev[0] >= prio:
                continue
            decoded = _decode_name_record(plat_id, enc_id, name_data[start:end])
            if decoded:
                best[name_id] = (prio, decoded)

        if 1 in best:
            result["family"] = best[1][1]
        if 2 in best:
            result["subfamily"] = best[2][1]
        if 16 in best:
            result["typographic_family"] = best[16][1]
        if 17 in best:
            result["typographic_subfamily"] = best[17][1]
        if 4 in best:
            result["full_name"] = best[4][1]
        if 6 in best:
            result["postscript"] = best[6][1]

    return result


def _xml_text(parent: Optional[ET.Element], tag: str) -> Optional[str]:
    if parent is None:
        return None
    elem = parent.find(tag)
    if elem is None or elem.text is None:
        return None
    val = elem.text.strip()
    return val or None


def parse_entitlements_xml(xml_path: Path) -> Dict[str, Dict[str, Any]]:
    """Parse Adobe entitlements.xml into a dict keyed by font ID string.

    Prefers entries with installState == 'OS' if duplicate IDs exist.
    """
    entries: Dict[str, Dict[str, Any]] = {}
    tree = ET.parse(str(xml_path))
    root = tree.getroot()

    for font_elem in root.iter("font"):
        font_id = _xml_text(font_elem, "id")
        if not font_id:
            continue
        props = font_elem.find("properties")
        src = props if props is not None else font_elem

        install_state = _xml_text(src, "installState") or _xml_text(font_elem, "installState")
        is_var_raw = (_xml_text(src, "isVariable") or _xml_text(font_elem, "isVariable") or "").lower()
        record: Dict[str, Any] = {
            "id": font_id,
            "fullName": _xml_text(src, "fullName") or _xml_text(font_elem, "fullName"),
            "familyName": _xml_text(src, "familyName") or _xml_text(font_elem, "familyName"),
            "variationName": _xml_text(src, "variationName") or _xml_text(font_elem, "variationName"),
            "familyURL": _xml_text(src, "familyURL") or _xml_text(font_elem, "familyURL"),
            "installState": install_state,
            "isVariable": is_var_raw == "true",
            "fvd": _xml_text(src, "fvd") or _xml_text(font_elem, "fvd"),
            "syncFontId": _xml_text(src, "syncFontId") or _xml_text(font_elem, "syncFontId"),
        }

        existing = entries.get(font_id)
        if existing is None:
            entries[font_id] = record
        elif record["installState"] == "OS" and existing.get("installState") != "OS":
            entries[font_id] = record

    return entries


def _check_readable_dir(path: Path) -> bool:
    """Verify path exists, is a directory, and can be listed via iterdir()."""
    try:
        if not path.exists() or not path.is_dir():
            return False
        next(path.iterdir(), None)
        return True
    except PermissionError as exc:
        raise PermissionDiagnosticError(
            f"Permission denied reading '{path}'. If running inside an agent sandbox, "
            f"approve read access outside the workspace and re-run."
        ) from exc
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM):
            raise PermissionDiagnosticError(
                f"Permission denied reading '{path}'. If running inside an agent sandbox, "
                f"approve read access outside the workspace and re-run."
            ) from exc
        raise


def _find_entitlements_in_root(root: Path) -> Optional[Path]:
    candidates = [
        root / ".c" / "entitlements.xml",
        root / "c" / "entitlements.xml",
        root / "entitlements.xml",
    ]
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except PermissionError as exc:
            raise PermissionDiagnosticError(
                f"Permission denied reading '{cand}'. Approve read access and re-run."
            ) from exc
    return None


def _find_font_dirs_in_root(root: Path) -> List[Path]:
    """Find the active OS-installed font directories (.r or r) under a livetype root."""
    found: List[Path] = []
    seen_real: set = set()
    for sub_name in (".r", "r"):
        sub = root / sub_name
        if _check_readable_dir(sub):
            resolved = str(sub.resolve())
            if resolved not in seen_real:
                seen_real.add(resolved)
                found.append(sub)
    if found:
        return found

    # Fallback: if the user passed a custom --roots directory containing font files directly.
    return [root]


def discover_fonts(
    custom_roots: Optional[Sequence[str]] = None,
    warn_stream: Any = None,
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Scan Adobe livetype roots and return (roots_found, font_records)."""
    if warn_stream is None:
        warn_stream = sys.stderr

    candidates = [Path(p).expanduser() for p in custom_roots] if custom_roots else candidate_roots()
    roots_found: List[str] = []
    seen_roots: set = set()
    fonts: List[Dict[str, Any]] = []
    seen_sources: set = set()

    for root in candidates:
        if not _check_readable_dir(root):
            continue
        resolved_root = str(root.resolve())
        if resolved_root in seen_roots:
            continue
        seen_roots.add(resolved_root)
        roots_found.append(str(root))

        xml_map: Dict[str, Dict[str, Any]] = {}
        xml_path = _find_entitlements_in_root(root)
        if xml_path is not None:
            try:
                xml_map = parse_entitlements_xml(xml_path)
            except PermissionError as exc:
                raise PermissionDiagnosticError(
                    f"Permission denied reading '{xml_path}'. Approve read access and re-run."
                ) from exc
            except (ET.ParseError, OSError) as exc:
                print(
                    f"Warning: could not parse '{xml_path}' ({exc}); falling back to OpenType name tables.",
                    file=warn_stream,
                )

        font_dirs = _find_font_dirs_in_root(root)
        for font_dir in font_dirs:
            try:
                entries = list(font_dir.iterdir())
            except PermissionError as exc:
                raise PermissionDiagnosticError(
                    f"Permission denied listing '{font_dir}'. Approve read access and re-run."
                ) from exc

            for entry in sorted(entries, key=lambda p: p.name):
                if entry.name in IGNORED_FILENAMES:
                    continue
                try:
                    if not entry.is_file():
                        continue
                except FileNotFoundError:
                    continue
                except PermissionError as exc:
                    raise PermissionDiagnosticError(
                        f"Permission denied accessing '{entry}'. Approve read access and re-run."
                    ) from exc

                if entry.suffix.lower() in (".xml", ".json", ".txt", ".md"):
                    continue

                resolved_src = str(entry.resolve())
                if resolved_src in seen_sources:
                    continue
                seen_sources.add(resolved_src)

                try:
                    sfnt = parse_sfnt_metadata(entry)
                except FileNotFoundError:
                    continue
                except PermissionError:
                    print(
                        f"Warning: skipped unreadable font file '{entry.name}' (permission denied).",
                        file=warn_stream,
                    )
                    continue
                except OSError as exc:
                    print(f"Warning: skipped unreadable file '{entry.name}' ({exc}).", file=warn_stream)
                    continue

                if sfnt["format"] == "encrypted/unknown":
                    print(
                        f"Warning: skipped encrypted or unrecognised font file '{entry.name}'.",
                        file=warn_stream,
                    )
                    continue

                font_id = extract_font_id(entry)
                xml_rec = xml_map.get(font_id)

                nt_family = sfnt.get("typographic_family") or sfnt.get("family")
                nt_variation = sfnt.get("typographic_subfamily") or sfnt.get("subfamily")
                nt_full = sfnt.get("full_name")
                nt_ps = sfnt.get("postscript")

                # Resolution order: 1. entitlements.xml, 2. OpenType name table, 3. filename stem
                if xml_rec is not None:
                    family = xml_rec.get("familyName") or nt_family or font_id
                    variation = xml_rec.get("variationName") or nt_variation or ""
                    full_name = xml_rec.get("fullName") or nt_full or (
                        f"{family} {variation}".strip() if variation else family
                    )
                    family_url = xml_rec.get("familyURL")
                    variable = bool(xml_rec.get("isVariable")) or bool(sfnt.get("has_fvar"))
                elif sfnt.get("name_unavailable"):
                    family = "name unavailable"
                    variation = ""
                    full_name = f"name unavailable ({font_id})"
                    family_url = None
                    variable = False
                else:
                    family = nt_family or font_id
                    variation = nt_variation or ""
                    full_name = nt_full or (
                        f"{family} {variation}".strip() if variation else family
                    )
                    family_url = None
                    variable = bool(sfnt.get("has_fvar"))

                fonts.append(
                    {
                        "id": font_id,
                        "family": family,
                        "variation": variation,
                        "full_name": full_name,
                        "postscript": nt_ps,
                        "format": sfnt["format"],
                        "variable": variable,
                        "source_path": str(entry),
                        "family_url": family_url,
                        "_xml": xml_rec,
                        "_name_table": {
                            "family": sfnt.get("family"),
                            "subfamily": sfnt.get("subfamily"),
                            "typographic_family": sfnt.get("typographic_family"),
                            "typographic_subfamily": sfnt.get("typographic_subfamily"),
                            "full_name": sfnt.get("full_name"),
                            "postscript": sfnt.get("postscript"),
                            "has_fvar": sfnt.get("has_fvar"),
                            "is_collection": sfnt.get("is_collection"),
                        },
                    }
                )

    fonts.sort(
        key=lambda f: (
            (f.get("family") or "").lower(),
            (f.get("variation") or "").lower(),
            f.get("id") or "",
        )
    )
    return roots_found, fonts


def public_font_record(font: Dict[str, Any]) -> Dict[str, Any]:
    """Strip internal metadata fields to emit the stable public JSON schema."""
    return {
        "id": font["id"],
        "family": font["family"],
        "variation": font["variation"],
        "full_name": font["full_name"],
        "postscript": font["postscript"],
        "format": font["format"],
        "variable": font["variable"],
        "source_path": font["source_path"],
        "family_url": font["family_url"],
    }


def filter_fonts(fonts: Sequence[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    """Case-insensitive multi-word AND search across full name, family, variation, PostScript and ID."""
    tokens = [tok for tok in query.strip().lower().split() if tok]
    if not tokens:
        return list(fonts)
    matched: List[Dict[str, Any]] = []
    for f in fonts:
        combined = " ".join(
            [
                f.get("full_name") or "",
                f.get("family") or "",
                f.get("variation") or "",
                f.get("postscript") or "",
                f.get("id") or "",
            ]
        ).lower()
        if all(tok in combined for tok in tokens):
            matched.append(f)
    return matched


def _is_path_inside(child: Path, parent: Path) -> bool:
    """Python 3.8+ safe check whether child resolves equal to or inside parent."""
    c_res = child.resolve()
    p_res = parent.resolve()
    return c_res == p_res or p_res in c_res.parents


def _sanitise_component(text: str) -> str:
    cleaned = UNSAFE_FILENAME_RE.sub("_", text)
    cleaned = WHITESPACE_RE.sub(" ", cleaned).strip(" .")
    return cleaned


def build_export_filename(font: Dict[str, Any], used_lower: set) -> str:
    """Build `<Family>-<variationName>.<ext>` (PostScript fallback), deduplicating collisions."""
    ext = FONT_EXTENSIONS.get(font.get("format") or "", ".otf")
    family = _sanitise_component(font.get("family") or "")
    variation = _sanitise_component(font.get("variation") or "")
    postscript = _sanitise_component(font.get("postscript") or "")

    if family and family != "name unavailable":
        base = f"{family}-{variation}" if variation else family
    elif postscript:
        base = postscript
    else:
        base = _sanitise_component(font.get("id") or "font") or "font"

    candidate = f"{base}{ext}"
    if candidate.lower() not in used_lower:
        used_lower.add(candidate.lower())
        return candidate

    counter = 2
    while True:
        numbered = f"{base}-{counter}{ext}"
        if numbered.lower() not in used_lower:
            used_lower.add(numbered.lower())
            return numbered
        counter += 1


def export_fonts(
    fonts: Sequence[Dict[str, Any]],
    query: str,
    out_dir: Path,
    overwrite: bool = False,
) -> Tuple[int, Dict[str, Any], Optional[str]]:
    """Copy matched fonts cleanly to out_dir and write export-manifest.json."""
    matched = filter_fonts(fonts, query)
    if not matched:
        return (EXIT_ERROR, {}, f"No synced Adobe Fonts matched '{query}'.")

    used_lower: set = set()
    plan: List[Tuple[Dict[str, Any], str, Path]] = []
    for font in matched:
        filename = build_export_filename(font, used_lower)
        dest = out_dir / filename
        plan.append((font, filename, dest))

    if not overwrite:
        existing = [dest for _, _, dest in plan if dest.exists()]
        if existing:
            first = existing[0]
            return (
                EXIT_ERROR,
                {},
                f"Refusing to overwrite existing file '{first}'. Re-run with --overwrite to replace.",
            )

    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return (EXIT_ERROR, {}, f"Could not create output directory '{out_dir}': {exc}")

    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest_entries: List[Dict[str, Any]] = []

    for font, filename, dest in plan:
        src = Path(font["source_path"])
        try:
            shutil.copy2(str(src), str(dest))
        except OSError as exc:
            return (EXIT_ERROR, {}, f"Failed to copy '{src}' to '{dest}': {exc}")

        manifest_entries.append(
            {
                "exported_file": filename,
                "exported_path": str(dest.resolve()),
                "source_path": font["source_path"],
                "format": font["format"],
                "variable": font["variable"],
                "resolved": public_font_record(font),
                "xml": font.get("_xml"),
                "name_table": font.get("_name_table"),
            }
        )

    manifest = {
        "schema_version": 1,
        "exported_at": timestamp,
        "query": query,
        "out_dir": str(out_dir.resolve()),
        "count": len(manifest_entries),
        "exports": manifest_entries,
    }

    manifest_path = out_dir / "export-manifest.json"
    try:
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        return (EXIT_ERROR, {}, f"Failed to write '{manifest_path}': {exc}")

    return (EXIT_OK, manifest, None)


def format_table(fonts: Sequence[Dict[str, Any]], roots_found: Sequence[str]) -> str:
    """Render a clean human-readable list of discovered fonts."""
    lines: List[str] = []
    lines.append(f"Roots found: {', '.join(roots_found)}")
    lines.append(f"Fonts found: {len(fonts)}")
    if not fonts:
        return "\n".join(lines)

    id_w = max(4, max(len(str(f["id"])) for f in fonts))
    fam_w = max(6, max(len(str(f["family"])) for f in fonts))
    var_w = max(9, max(len(str(f["variation"] or "-")) for f in fonts))

    header = f"{'ID':<{id_w}}  {'FAMILY':<{fam_w}}  {'VARIATION':<{var_w}}  {'FMT':<5}  VAR"
    lines.append(header)
    lines.append("-" * len(header))
    for f in fonts:
        var_flag = "yes" if f["variable"] else "no"
        variation = f["variation"] or "-"
        lines.append(
            f"{f['id']:<{id_w}}  {f['family']:<{fam_w}}  {variation:<{var_w}}  {f['format']:<5}  {var_flag}"
        )
    return "\n".join(lines)


def run_selftest(custom_roots: Optional[Sequence[str]] = None) -> int:
    """Exercise XML parsing, OpenType name-table fallback, magic bytes, and export."""
    script_dir = Path(__file__).resolve().parent
    default_fixture_root = script_dir.parent / "tests" / "fixtures"
    roots = list(custom_roots) if custom_roots else [str(default_fixture_root)]

    try:
        roots_found, fonts = discover_fonts(custom_roots=roots)
    except PermissionDiagnosticError as exc:
        print(f"Selftest failed: {exc}", file=sys.stderr)
        return EXIT_PERMISSION

    if not roots_found:
        print(f"Selftest failed: fixture root not found ({roots[0]}).", file=sys.stderr)
        return EXIT_NO_ROOTS

    if len(fonts) < 2:
        print(
            f"Selftest failed: expected at least 2 fixture fonts (XML + name-table fallback), got {len(fonts)}.",
            file=sys.stderr,
        )
        return EXIT_ERROR

    by_id = {f["id"]: f for f in fonts}

    # Check 1: XML-mapped font (verifying installState=OS preference over CC)
    xml_font = by_id.get("99001")
    if not xml_font or xml_font["family"] != "Fixture Sans" or xml_font["variation"] != "Regular":
        print(f"Selftest failed: XML mapping mismatch: {xml_font}", file=sys.stderr)
        return EXIT_ERROR
    if xml_font.get("family_url") != "https://fonts.adobe.com/fonts/fixture-sans":
        print(f"Selftest failed: expected OS family_url on XML fixture font, got {xml_font.get('family_url')}", file=sys.stderr)
        return EXIT_ERROR
    if xml_font.get("format") != "otf" or xml_font.get("variable") is not False:
        print(f"Selftest failed: unexpected format/variable on 99001: {xml_font}", file=sys.stderr)
        return EXIT_ERROR

    # Check 2: OpenType name-table fallback (no XML entry) + fvar variable flag
    nt_font = by_id.get("99002")
    if not nt_font or nt_font["_xml"] is not None:
        print(f"Selftest failed: expected name-table-only fixture 99002, got {nt_font}", file=sys.stderr)
        return EXIT_ERROR
    if nt_font["family"] != "Fixture Var" or nt_font["postscript"] != "FixtureVar-Regular":
        print(f"Selftest failed: name-table fallback mismatch: {nt_font}", file=sys.stderr)
        return EXIT_ERROR
    if nt_font.get("format") != "ttf" or nt_font.get("variable") is not True:
        print(f"Selftest failed: expected variable ttf on 99002, got {nt_font}", file=sys.stderr)
        return EXIT_ERROR

    # Check 3: Magic-byte classification unit assertions
    magic_checks = [
        (b"OTTO", "otf"),
        (b"\x00\x01\x00\x00", "ttf"),
        (b"true", "ttf"),
        (b"ttcf", "ttc"),
        (b"wOF2", "woff2"),
        (b"\xde\xad\xbe\xef", "encrypted/unknown"),
    ]
    for sample, expected_fmt in magic_checks:
        got_fmt, _, _ = detect_format_from_magic(sample)
        if got_fmt != expected_fmt:
            print(f"Selftest failed: magic {sample!r} -> {got_fmt}, expected {expected_fmt}", file=sys.stderr)
            return EXIT_ERROR

    # Check 3b: Multi-word AND search ('fixture regular' matches 'Fixture Sans Regular')
    mw = filter_fonts(fonts, "fixture regular")
    if len(mw) < 1 or not any(f["id"] == "99001" for f in mw):
        print(f"Selftest failed: multi-word AND search failed: {mw}", file=sys.stderr)
        return EXIT_ERROR

    # Check 3c: Refuse exporting inside a detected root & refuse empty --export ""
    root_path = Path(roots_found[0])
    if not _is_path_inside(root_path / ".r", root_path):
        print("Selftest failed: _is_path_inside check failed.", file=sys.stderr)
        return EXIT_ERROR
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        rc_empty = main(["--roots", str(root_path), "--export", "", "--out", "/tmp/unused"])
    if rc_empty == EXIT_OK:
        print("Selftest failed: empty --export '' unexpectedly succeeded.", file=sys.stderr)
        return EXIT_ERROR

    # Check 4: Export + manifest + overwrite refusal + overwrite success in a temp directory
    with tempfile.TemporaryDirectory(prefix="adobe-font-finder-selftest-") as tmpdir:
        out_dir = Path(tmpdir)
        rc, manifest, err = export_fonts(fonts, "fixture sans", out_dir, overwrite=False)
        if rc != EXIT_OK or err:
            print(f"Selftest failed: initial export failed: {err}", file=sys.stderr)
            return EXIT_ERROR
        expected_file = out_dir / "Fixture Sans-Regular.otf"
        if not expected_file.is_file():
            expected_file = out_dir / "Fixture Sans-Regular.ttf"
        if not expected_file.is_file() or not (out_dir / "export-manifest.json").is_file():
            print("Selftest failed: expected exported font and export-manifest.json.", file=sys.stderr)
            return EXIT_ERROR

        # Re-run without --overwrite must refuse
        rc2, _, err2 = export_fonts(fonts, "fixture sans", out_dir, overwrite=False)
        if rc2 == EXIT_OK:
            print("Selftest failed: re-export without --overwrite unexpectedly succeeded.", file=sys.stderr)
            return EXIT_ERROR

        # Re-run with --overwrite must succeed
        rc3, _, err3 = export_fonts(fonts, "fixture sans", out_dir, overwrite=True)
        if rc3 != EXIT_OK or err3:
            print(f"Selftest failed: re-export with --overwrite failed: {err3}", file=sys.stderr)
            return EXIT_ERROR

    print(
        f"Selftest passed: {len(fonts)} fixture fonts verified "
        f"(XML mapping, OpenType name-table fallback, magic bytes, export & overwrite guard)."
    )
    return EXIT_OK


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Locate synced Adobe Creative Cloud font files (read-only) and copy cleanly.",
    )
    parser.add_argument("--list", action="store_true", help="List all synced OS-installed Adobe Fonts.")
    parser.add_argument("--search", metavar="QUERY", help="Search synced Adobe Fonts by family, style, PostScript name or ID.")
    parser.add_argument("--export", metavar="QUERY", help="Copy matching fonts to --out with clean filenames.")
    parser.add_argument("--out", metavar="DIR", help="Destination folder for --export.")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing files in --out when exporting.")
    parser.add_argument("--json", action="store_true", help="Emit stable JSON output for scripts and AI agents.")
    parser.add_argument(
        "--roots",
        action="append",
        metavar="PATH",
        help="Override candidate livetype root directories (repeatable).",
    )
    parser.add_argument("--selftest", action="store_true", help="Run built-in fixture tests without needing Adobe.")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest(custom_roots=args.roots)

    if args.export is not None and args.search is not None:
        print("Error: cannot combine --search and --export; pass your query directly to --export.", file=sys.stderr)
        return EXIT_ERROR

    if args.export is not None:
        if not args.export.strip():
            print("Error: --export requires a non-empty search query.", file=sys.stderr)
            return EXIT_ERROR
        if not args.out:
            print("Error: --export requires --out <dir>.", file=sys.stderr)
            return EXIT_ERROR

    try:
        roots_found, fonts = discover_fonts(custom_roots=args.roots)
    except PermissionDiagnosticError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_PERMISSION
    except OSError as exc:
        print(f"Error: failed to read font directories ({exc}).", file=sys.stderr)
        return EXIT_ERROR

    if not roots_found:
        print(
            "Creative Cloud not detected, or no fonts synced yet. "
            "Pass --roots <path> to specify a livetype folder manually.",
            file=sys.stderr,
        )
        return EXIT_NO_ROOTS

    if args.export is not None:
        out_path = Path(args.out).expanduser()
        for r_str in roots_found:
            if _is_path_inside(out_path, Path(r_str)):
                print(
                    f"Error: refusing to export into Adobe font root '{r_str}'. Choose a separate --out directory.",
                    file=sys.stderr,
                )
                return EXIT_ERROR
        rc, manifest, err = export_fonts(
            fonts, query=args.export, out_dir=out_path, overwrite=args.overwrite
        )
        if rc != EXIT_OK:
            print(f"Error: {err}", file=sys.stderr)
            return rc
        if args.json:
            print(json.dumps(manifest, indent=2))
        else:
            print(f"Exported {manifest['count']} font(s) to {manifest['out_dir']}:")
            for item in manifest["exports"]:
                print(f"  - {item['exported_file']} (from {item['source_path']})")
            print(f"Manifest written: {Path(manifest['out_dir']) / 'export-manifest.json'}")
        return EXIT_OK

    selected = filter_fonts(fonts, args.search) if args.search is not None else fonts

    if args.json:
        payload = {
            "roots_found": roots_found,
            "fonts": [public_font_record(f) for f in selected],
        }
        print(json.dumps(payload, indent=2))
        return EXIT_OK

    # Default to listing if --list, --search, or no action flag was supplied
    print(format_table(selected, roots_found))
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
