#!/usr/bin/env python3
"""Inspect local font files (or an adobe-font-finder export-manifest.json)
and generate a clean, interactive local HTML type specimen sheet.

Python 3.8+ standard library only. Strictly read-only on source fonts.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import html
import json
import os
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import quote

EXIT_OK = 0
EXIT_ERROR = 1

FONT_SUFFIXES = {".otf", ".ttf", ".ttc", ".woff2", ".woff"}
IGNORED_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}

WEIGHT_NAMES = {
    100: "Thin",
    200: "ExtraLight",
    300: "Light",
    400: "Regular",
    500: "Medium",
    600: "SemiBold",
    700: "Bold",
    800: "ExtraBold",
    900: "Black",
}


def detect_format(magic: bytes) -> Tuple[str, bool, bool]:
    if len(magic) < 4:
        return ("unknown", False, False)
    tag = magic[:4]
    if tag == b"OTTO":
        return ("otf", True, False)
    if tag in (b"\x00\x01\x00\x00", b"true"):
        return ("ttf", True, False)
    if tag == b"ttcf":
        return ("ttc", True, True)
    if tag == b"wOF2":
        return ("woff2", False, False)
    if tag == b"wOFF":
        return ("woff", False, False)
    return ("unknown", False, False)


def _decode_name(plat_id: int, enc_id: int, raw: bytes) -> Optional[str]:
    try:
        if plat_id in (0, 3):
            text = raw.decode("utf-16-be", errors="replace")
        elif plat_id == 1:
            text = raw.decode("mac_roman" if enc_id == 0 else "latin-1", errors="replace")
        else:
            text = raw.decode("utf-8", errors="replace")
    except Exception:
        return None
    cleaned = text.replace("\x00", "").strip()
    return cleaned or None


def _name_prio(plat_id: int, enc_id: int, lang_id: int) -> int:
    if plat_id == 3 and enc_id in (1, 10) and lang_id == 0x0409:
        return 100
    if plat_id == 3 and enc_id in (1, 10):
        return 80
    if plat_id == 3:
        return 70
    if plat_id == 0:
        return 60
    if plat_id == 1 and enc_id == 0 and lang_id == 0:
        return 50
    if plat_id == 1:
        return 30
    return 10


def _parse_name_table(data: bytes) -> Dict[int, str]:
    if len(data) < 6:
        return {}
    _fmt, count, str_off = struct.unpack_from(">HHH", data, 0)
    targets = {1, 2, 4, 5, 6, 9, 13, 16, 17}
    best: Dict[int, Tuple[int, str]] = {}
    for idx in range(count):
        pos = 6 + idx * 12
        if pos + 12 > len(data):
            break
        plat, enc, lang, nid, length, rel = struct.unpack_from(">HHHHHH", data, pos)
        if nid not in targets or length == 0:
            continue
        start = str_off + rel
        end = start + length
        if end > len(data):
            continue
        prio = _name_prio(plat, enc, lang)
        prev = best.get(nid)
        if prev is not None and prev[0] >= prio:
            continue
        decoded = _decode_name(plat, enc, data[start:end])
        if decoded:
            best[nid] = (prio, decoded)
    return {k: v[1] for k, v in best.items()}


def _parse_fvar_table(data: bytes) -> List[Dict[str, Any]]:
    if len(data) < 16:
        return []
    _maj, _min, axes_off, _res, axis_count, axis_size = struct.unpack_from(">HHHHHH", data, 0)
    if axis_size < 20:
        return []
    axes: List[Dict[str, Any]] = []
    for i in range(axis_count):
        pos = axes_off + i * axis_size
        if pos + 20 > len(data):
            break
        tag_b, min_f, def_f, max_f, _flags, _name_id = struct.unpack_from(">4siiiHH", data, pos)
        axes.append(
            {
                "tag": tag_b.decode("ascii", errors="replace"),
                "min": round(min_f / 65536.0, 2),
                "default": round(def_f / 65536.0, 2),
                "max": round(max_f / 65536.0, 2),
            }
        )
    return axes


def _parse_feature_tags(data: bytes) -> Set[str]:
    """Extract 4-char OpenType feature tags from GSUB or GPOS table."""
    tags: Set[str] = set()
    if len(data) < 10:
        return tags
    _maj, _min, _script_off, feat_off = struct.unpack_from(">HHHH", data, 0)
    if feat_off == 0 or feat_off + 2 > len(data):
        return tags
    feat_count = struct.unpack_from(">H", data, feat_off)[0]
    for i in range(feat_count):
        pos = feat_off + 2 + i * 6
        if pos + 6 > len(data):
            break
        tag_b = data[pos : pos + 4]
        try:
            tag = tag_b.decode("ascii")
        except UnicodeDecodeError:
            continue
        if all(32 <= ord(c) <= 126 for c in tag):
            tags.add(tag.strip())
    return tags


def _parse_cmap_coverage(data: bytes) -> Tuple[int, List[str]]:
    """Return (mapped_codepoint_count, list_of_script_buckets) from cmap format 4/12."""
    if len(data) < 4:
        return (0, [])
    _ver, num_tables = struct.unpack_from(">HH", data, 0)
    subtables: List[Tuple[int, int, int]] = []
    for i in range(num_tables):
        pos = 4 + i * 8
        if pos + 8 > len(data):
            break
        plat, enc, off = struct.unpack_from(">HHI", data, pos)
        if plat in (0, 3):
            subtables.append((plat, enc, off))

    codepoints: Set[int] = set()
    # Prefer format 12 (full Unicode), fallback to format 4 (BMP)
    chosen_off: Optional[int] = None
    chosen_fmt = 0
    for _plat, _enc, off in subtables:
        if off + 2 > len(data):
            continue
        fmt = struct.unpack_from(">H", data, off)[0]
        if fmt == 12:
            chosen_off = off
            chosen_fmt = 12
            break
        if fmt == 4 and chosen_fmt != 4:
            chosen_off = off
            chosen_fmt = 4

    if chosen_off is None:
        return (0, [])

    if chosen_fmt == 12 and chosen_off + 16 <= len(data):
        num_groups = struct.unpack_from(">I", data, chosen_off + 12)[0]
        for g in range(min(num_groups, 10000)):
            pos = chosen_off + 16 + g * 12
            if pos + 12 > len(data):
                break
            start_c, end_c, _gid = struct.unpack_from(">III", data, pos)
            if end_c >= start_c:
                # Cap range expansion only for sanity
                span = min(end_c - start_c + 1, 65536)
                for cp in range(start_c, start_c + span):
                    codepoints.add(cp)
    elif chosen_fmt == 4 and chosen_off + 14 <= len(data):
        seg_count_x2 = struct.unpack_from(">H", data, chosen_off + 6)[0]
        seg_count = seg_count_x2 // 2
        end_base = chosen_off + 14
        start_base = end_base + seg_count_x2 + 2
        if start_base + seg_count_x2 <= len(data):
            for s in range(seg_count):
                end_c = struct.unpack_from(">H", data, end_base + s * 2)[0]
                start_c = struct.unpack_from(">H", data, start_base + s * 2)[0]
                if start_c == 0xFFFF and end_c == 0xFFFF:
                    continue
                if end_c >= start_c:
                    for cp in range(start_c, end_c + 1):
                        codepoints.add(cp)

    scripts: List[str] = []
    if any(0x0041 <= cp <= 0x007A for cp in codepoints):
        scripts.append("Basic Latin")
    if any(0x00C0 <= cp <= 0x024F for cp in codepoints):
        scripts.append("Latin Extended")
    if any(0x20A0 <= cp <= 0x20CF or cp in (0x00A3, 0x20AC, 0x0024) for cp in codepoints):
        scripts.append("Currency")
    if any(0x0370 <= cp <= 0x03FF for cp in codepoints):
        scripts.append("Greek")
    if any(0x0400 <= cp <= 0x04FF for cp in codepoints):
        scripts.append("Cyrillic")
    return (len(codepoints), scripts)


def inspect_font(path: Path, manifest_meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Read binary font metadata with zero third-party dependencies."""
    stat = path.stat()
    info: Dict[str, Any] = {
        "file_name": path.name,
        "path": str(path.resolve()),
        "size_bytes": stat.st_size,
        "format": "unknown",
        "family": path.stem,
        "variation": "Regular",
        "full_name": path.stem,
        "postscript": None,
        "version": None,
        "designer": None,
        "weight_class": None,
        "weight_label": None,
        "italic": False,
        "units_per_em": None,
        "glyph_count": None,
        "variable": False,
        "axes": [],
        "features": [],
        "unicode_count": 0,
        "scripts": [],
        "family_url": None,
    }

    with path.open("rb") as fh:
        head = fh.read(512)
        fmt, readable, is_ttc = detect_format(head)
        info["format"] = fmt
        if fmt == "unknown":
            raise ValueError(f"'{path.name}' is not a recognised font binary (invalid magic bytes).")
        if not readable:
            return _merge_manifest(info, manifest_meta)

        sfnt_offset = 0
        if is_ttc:
            if len(head) < 16:
                return _merge_manifest(info, manifest_meta)
            _tag, _maj, _min, num_fonts = struct.unpack_from(">4sHHI", head, 0)
            if num_fonts < 1:
                return _merge_manifest(info, manifest_meta)
            sfnt_offset = struct.unpack_from(">I", head, 12)[0]
            fh.seek(sfnt_offset)
            head = fh.read(512)

        if len(head) < 12:
            return _merge_manifest(info, manifest_meta)

        _ver, num_tables, _sr, _es, _rs = struct.unpack_from(">4sHHHH", head, 0)
        dir_end = 12 + num_tables * 16
        if dir_end > len(head):
            fh.seek(sfnt_offset)
            head = fh.read(dir_end)
            if len(head) < dir_end:
                return _merge_manifest(info, manifest_meta)

        tables: Dict[bytes, Tuple[int, int]] = {}
        for i in range(num_tables):
            off = 12 + i * 16
            tag, _cs, tbl_off, tbl_len = struct.unpack_from(">4sIII", head, off)
            tables[tag] = (tbl_off, tbl_len)

        def read_table(tag: bytes, max_len: int = 8 * 1024 * 1024) -> Optional[bytes]:
            loc = tables.get(tag)
            if not loc:
                return None
            t_off, t_len = loc
            if t_len <= 0 or t_len > max_len:
                return None
            fh.seek(t_off)
            return fh.read(t_len)

        name_data = read_table(b"name")
        if name_data:
            names = _parse_name_table(name_data)
            info["family"] = names.get(16) or names.get(1) or info["family"]
            info["variation"] = names.get(17) or names.get(2) or info["variation"]
            info["full_name"] = names.get(4) or f"{info['family']} {info['variation']}".strip()
            info["postscript"] = names.get(6)
            info["version"] = names.get(5)
            info["designer"] = names.get(9)

        head_data = read_table(b"head", max_len=256)
        if head_data and len(head_data) >= 20:
            upm = struct.unpack_from(">H", head_data, 18)[0]
            if upm > 0:
                info["units_per_em"] = upm

        maxp_data = read_table(b"maxp", max_len=128)
        if maxp_data and len(maxp_data) >= 6:
            info["glyph_count"] = struct.unpack_from(">H", maxp_data, 4)[0]

        os2_data = read_table(b"OS/2", max_len=256)
        if os2_data and len(os2_data) >= 64:
            weight_class = struct.unpack_from(">H", os2_data, 4)[0]
            fs_selection = struct.unpack_from(">H", os2_data, 62)[0]
            info["weight_class"] = weight_class
            info["weight_label"] = WEIGHT_NAMES.get(
                int(round(weight_class / 100.0) * 100), str(weight_class)
            )
            info["italic"] = bool(fs_selection & 0x01)

        fvar_data = read_table(b"fvar", max_len=256 * 1024)
        if fvar_data:
            info["variable"] = True
            info["axes"] = _parse_fvar_table(fvar_data)

        features: Set[str] = set()
        for ftag in (b"GSUB", b"GPOS"):
            tdata = read_table(ftag)
            if tdata:
                features.update(_parse_feature_tags(tdata))
        info["features"] = sorted(features)

        cmap_data = read_table(b"cmap")
        if cmap_data:
            ucount, scripts = _parse_cmap_coverage(cmap_data)
            info["unicode_count"] = ucount
            info["scripts"] = scripts

    return _merge_manifest(info, manifest_meta)


def _merge_manifest(info: Dict[str, Any], meta: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not meta:
        return info
    resolved = meta.get("resolved") or {}
    if resolved.get("family"):
        info["family"] = resolved["family"]
    if resolved.get("variation"):
        info["variation"] = resolved["variation"]
    if resolved.get("full_name"):
        info["full_name"] = resolved["full_name"]
    if resolved.get("family_url"):
        info["family_url"] = resolved["family_url"]
    if resolved.get("variable"):
        info["variable"] = True
    return info


def collect_inputs(
    manifest_path: Optional[Path],
    input_paths: Sequence[str],
) -> List[Tuple[Path, Optional[Dict[str, Any]]]]:
    """Collect (font_path, optional_manifest_entry) pairs."""
    collected: List[Tuple[Path, Optional[Dict[str, Any]]]] = []
    seen: Set[str] = set()

    if manifest_path is not None:
        if not manifest_path.is_file():
            raise FileNotFoundError(f"Manifest not found: '{manifest_path}'")
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_dir = manifest_path.resolve().parent
        for item in raw.get("exports", []):
            p = Path(item.get("exported_path", ""))
            if not p.is_file() and item.get("exported_file"):
                p = manifest_dir / item["exported_file"]
            if not p.is_file():
                continue
            key = str(p.resolve())
            if key not in seen:
                seen.add(key)
                collected.append((p, item))

    for raw_p in input_paths:
        p = Path(raw_p).expanduser()
        if not p.exists():
            raise FileNotFoundError(f"Path not found: '{p}'")
        if p.is_file():
            if p.name == "export-manifest.json":
                for pair in collect_inputs(p, []):
                    key = str(pair[0].resolve())
                    if key not in seen:
                        seen.add(key)
                        collected.append(pair)
                continue
            key = str(p.resolve())
            if key not in seen:
                seen.add(key)
                collected.append((p, None))
        elif p.is_dir():
            manifest_inside = p / "export-manifest.json"
            if manifest_inside.is_file():
                for pair in collect_inputs(manifest_inside, []):
                    key = str(pair[0].resolve())
                    if key not in seen:
                        seen.add(key)
                        collected.append(pair)
            for child in sorted(p.iterdir(), key=lambda x: x.name):
                if child.name in IGNORED_FILES or not child.is_file():
                    continue
                if child.suffix.lower() not in FONT_SUFFIXES:
                    continue
                key = str(child.resolve())
                if key not in seen:
                    seen.add(key)
                    collected.append((child, None))

    return collected


def _font_src_url(font_path: Path, html_out: Path, embed: bool = False, fmt: str = "otf") -> str:
    if embed:
        mime = {
            "otf": "font/otf",
            "ttf": "font/ttf",
            "woff2": "font/woff2",
            "woff": "font/woff",
        }.get(fmt, "application/octet-stream")
        b64 = base64.b64encode(font_path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    try:
        rel = os.path.relpath(font_path.resolve(), html_out.resolve().parent)
        return quote(rel.replace(os.sep, "/"))
    except ValueError:
        return font_path.resolve().as_uri()


def _format_size(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.2f} MB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes} B"


def render_html(fonts: Sequence[Dict[str, Any]], out_path: Path, title: str, embed: bool = False) -> str:
    """Build a sleek local HTML type specimen sheet (linked or --embed base64)."""
    font_face_blocks: List[str] = []
    cards: List[str] = []
    generated_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    for idx, f in enumerate(fonts):
        css_family = f"SpecimenFont_{idx}"
        src_url = _font_src_url(Path(f["path"]), out_path, embed=embed, fmt=f["format"])
        fmt_hint = {
            "otf": "opentype",
            "ttf": "truetype",
            "woff2": "woff2",
            "woff": "woff",
        }.get(f["format"], "opentype")
        font_face_blocks.append(
            f"@font-face {{\n"
            f"  font-family: '{css_family}';\n"
            f"  src: url('{src_url}') format('{fmt_hint}');\n"
            f"  font-display: swap;\n"
            f"}}"
        )

        meta_items = [
            f["format"].upper(),
            _format_size(f["size_bytes"]),
        ]
        if f.get("weight_class"):
            meta_items.append(f"Weight {f['weight_class']} ({f.get('weight_label') or ''})")
        if f.get("glyph_count"):
            meta_items.append(f"{f['glyph_count']} glyphs")
        if f.get("units_per_em"):
            meta_items.append(f"{f['units_per_em']} UPM")
        if f.get("variable"):
            meta_items.append("Variable")

        meta_html = "".join(f"<span>{html.escape(m)}</span>" for m in meta_items)
        url_html = ""
        if f.get("family_url"):
            safe_url = html.escape(f["family_url"])
            url_html = f'<a class="ext-link" href="{safe_url}" target="_blank" rel="noopener">Adobe Fonts ↗</a>'

        axes_html = ""
        if f.get("axes"):
            sliders = []
            for ax in f["axes"]:
                tag = html.escape(ax["tag"])
                sliders.append(
                    f'<label class="axis-ctrl"><span>{tag} <strong data-axis-val="{tag}">{ax["default"]}</strong></span>'
                    f'<input type="range" min="{ax["min"]}" max="{ax["max"]}" value="{ax["default"]}" step="1" '
                    f'data-card="{idx}" data-axis="{tag}" oninput="updateAxes({idx})"></label>'
                )
            axes_html = f'<div class="axes-row">{"".join(sliders)}</div>'

        features_html = ""
        shown_feats = [t for t in f.get("features", []) if t not in ("aalt", "locl", "ccmp")][:14]
        if shown_feats:
            pills = "".join(
                f'<button type="button" class="feat-pill" data-card="{idx}" data-feat="{html.escape(tag)}" '
                f'onclick="toggleFeature(this, {idx})">{html.escape(tag)}</button>'
                for tag in shown_feats
            )
            features_html = f'<div class="feat-row"><span class="row-label">OpenType</span>{pills}</div>'

        scripts_text = ", ".join(f.get("scripts") or ["Unchecked"])
        ps_text = html.escape(f.get("postscript") or f["file_name"])

        cards.append(
            f"""
    <section class="specimen-card" id="card-{idx}" data-card="{idx}">
      <header class="card-head">
        <div>
          <h2>{html.escape(f['family'])} <span class="style-name">{html.escape(f['variation'] or '')}</span></h2>
          <div class="meta-line">{meta_html}<span>PS: {ps_text}</span><span>Scripts: {html.escape(scripts_text)}</span></div>
        </div>
        {url_html}
      </header>
      {axes_html}
      {features_html}
      <div class="hero-sample live-target" style="font-family: '{css_family}', sans-serif;" contenteditable="true" spellcheck="false">
        Sphinx of black quartz, judge my vow. 0123456789
      </div>
      <div class="ramp" style="font-family: '{css_family}', sans-serif;">
        <div class="ramp-row"><span class="px">48px</span><span class="sample" style="font-size:48px">Manchester Studio Typography &amp; Co.</span></div>
        <div class="ramp-row"><span class="px">28px</span><span class="sample" style="font-size:28px">Pack my box with five dozen liquor jugs — £19.50 / 24h</span></div>
        <div class="ramp-row"><span class="px">16px</span><span class="sample" style="font-size:16px">Good typography stays out of the way until you need it to carry the whole room. Clear hierarchy, honest rhythm, clean kerning pairs: AV Ta We Yo fi fl.</span></div>
        <div class="ramp-row"><span class="px">12px</span><span class="sample" style="font-size:12px">UPPERCASE CAPTION · 0123456789 · £$€% · SMALL PRINT LEGIBILITY CHECK AT TWELVE PIXELS</span></div>
      </div>
      <details class="glyph-grid-wrap">
        <summary>Character set preview</summary>
        <div class="glyph-grid" style="font-family: '{css_family}', sans-serif;">
          ABCDEFGHIJKLMNOPQRSTUVWXYZ<br>
          abcdefghijklmnopqrstuvwxyz<br>
          0123456789 £ $ € % &amp; @ # * ( ) [ ] {{ }} / \\ — – - + = ? ! : ; , . &ldquo; &rdquo; &lsquo; &rsquo;
        </div>
      </details>
    </section>"""
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
{chr(10).join(font_face_blocks)}

:root {{
  --bg: #0b0d0c;
  --surface: #121614;
  --border: #222a25;
  --text: #edf2ee;
  --muted: #8a998f;
  --accent: #3ddc84;
  --sample-size: 56px;
  --sample-track: 0em;
  --sample-lead: 1.15;
}}
body.light {{
  --bg: #f5f6f4;
  --surface: #ffffff;
  --border: #dce0dc;
  --text: #111512;
  --muted: #5a665e;
  --accent: #0f8a4b;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  line-height: 1.5;
}}
.topbar {{
  position: sticky;
  top: 0;
  z-index: 10;
  background: var(--bg);
  border-bottom: 1px solid var(--border);
  padding: 16px 28px;
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
}}
.brand {{ font-weight: 600; font-size: 15px; letter-spacing: 0.02em; }}
.brand span {{ color: var(--accent); margin-right: 8px; }}
.controls {{ display: flex; flex-wrap: wrap; gap: 14px; align-items: center; font-size: 13px; color: var(--muted); }}
.controls input[type="text"] {{
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 10px;
  width: 240px;
}}
.controls label {{ display: flex; align-items: center; gap: 6px; }}
.theme-btn {{
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 12px;
  cursor: pointer;
  font-size: 13px;
}}
.theme-btn:hover {{ border-color: var(--accent); }}
main {{ max-width: 1180px; margin: 0 auto; padding: 28px; display: grid; gap: 24px; }}
.specimen-card {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 24px 28px;
}}
.card-head {{
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  border-bottom: 1px solid var(--border);
  padding-bottom: 14px;
  margin-bottom: 18px;
}}
.card-head h2 {{ margin: 0 0 6px; font-size: 20px; font-weight: 600; }}
.style-name {{ color: var(--accent); font-weight: 400; margin-left: 6px; }}
.meta-line {{ display: flex; flex-wrap: wrap; gap: 12px; font-size: 12px; color: var(--muted); }}
.ext-link {{ color: var(--accent); text-decoration: none; font-size: 13px; white-space: nowrap; }}
.ext-link:hover {{ text-decoration: underline; }}
.axes-row, .feat-row {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px; }}
.axis-ctrl {{ font-size: 12px; color: var(--muted); display: flex; align-items: center; gap: 8px; }}
.row-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }}
.feat-pill {{
  background: transparent;
  color: var(--muted);
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 3px 8px;
  font-family: ui-monospace, SFMono-Regular, monospace;
  font-size: 11px;
  cursor: pointer;
}}
.feat-pill.active {{ border-color: var(--accent); color: var(--accent); }}
.hero-sample {{
  font-size: var(--sample-size);
  letter-spacing: var(--sample-track);
  line-height: var(--sample-lead);
  padding: 16px 0 22px;
  outline: none;
  word-break: break-word;
}}
.ramp {{ display: grid; gap: 12px; border-top: 1px solid var(--border); padding-top: 16px; }}
.ramp-row {{ display: grid; grid-template-columns: 52px 1fr; gap: 14px; align-items: baseline; }}
.px {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: 11px; color: var(--muted); }}
.glyph-grid-wrap {{ margin-top: 18px; border-top: 1px solid var(--border); padding-top: 12px; }}
.glyph-grid-wrap summary {{ cursor: pointer; font-size: 12px; color: var(--muted); }}
.glyph-grid {{ margin-top: 12px; font-size: 24px; line-height: 1.6; letter-spacing: 0.06em; word-break: break-word; }}
footer {{ max-width: 1180px; margin: 0 auto 36px; padding: 0 28px; font-size: 12px; color: var(--muted); }}
</style>
</head>
<body>
  <header class="topbar">
    <div class="brand"><span>●</span>{html.escape(title)} ({len(fonts)} font{"s" if len(fonts) != 1 else ""})</div>
    <div class="controls">
      <input type="text" id="globalText" placeholder="Type custom sample text..." oninput="syncText(this.value)">
      <label>Size <input type="range" min="20" max="120" value="56" oninput="document.documentElement.style.setProperty('--sample-size', this.value + 'px')"></label>
      <label>Track <input type="range" min="-0.08" max="0.2" step="0.01" value="0" oninput="document.documentElement.style.setProperty('--sample-track', this.value + 'em')"></label>
      <button type="button" class="theme-btn" onclick="document.body.classList.toggle('light')">Light / Dark</button>
    </div>
  </header>
  <main>
    {"".join(cards)}
  </main>
  <footer>Generated locally by font-specimen on {generated_at}. No network calls made.</footer>
<script>
function syncText(val) {{
  const text = val || "Sphinx of black quartz, judge my vow. 0123456789";
  document.querySelectorAll('.live-target').forEach(el => {{ el.textContent = text; }});
}}
function updateAxes(cardIdx) {{
  const card = document.getElementById('card-' + cardIdx);
  const inputs = card.querySelectorAll('input[data-axis]');
  const parts = [];
  inputs.forEach(inp => {{
    const tag = inp.dataset.axis;
    const val = inp.value;
    const label = card.querySelector('[data-axis-val="' + tag + '"]');
    if (label) label.textContent = val;
    parts.push('"' + tag + '" ' + val);
  }});
  const setting = parts.join(', ');
  card.querySelectorAll('.live-target, .ramp, .glyph-grid').forEach(el => {{
    el.style.fontVariationSettings = setting;
  }});
}}
function toggleFeature(btn, cardIdx) {{
  btn.classList.toggle('active');
  const card = document.getElementById('card-' + cardIdx);
  const active = Array.from(card.querySelectorAll('.feat-pill.active')).map(b => '"' + b.dataset.feat + '" 1');
  const setting = active.length ? active.join(', ') : 'normal';
  card.querySelectorAll('.live-target, .ramp, .glyph-grid').forEach(el => {{
    el.style.fontFeatureSettings = setting;
  }});
}}
</script>
</body>
</html>
"""


def _build_synthetic_test_font(dest: Path) -> None:
    """Create a minimal synthetic SFNT font with name, head, maxp, OS/2 and fvar tables."""
    def pad4(b: bytes) -> bytes:
        rem = len(b) % 4
        return b if rem == 0 else b + b"\x00" * (4 - rem)

    def csum(d: bytes) -> int:
        p = pad4(d)
        return sum(struct.unpack(f">{len(p)//4}I", p)) & 0xFFFFFFFF

    pairs = [(1, "Specimen Test"), (2, "Regular"), (4, "Specimen Test Regular"), (6, "SpecimenTest-Regular")]
    recs = []
    blob = bytearray()
    for nid, txt in pairs:
        raw = txt.encode("utf-16-be")
        recs.append((3, 1, 0x0409, nid, len(raw), len(blob)))
        blob.extend(raw)
    name_tbl = struct.pack(">HHH", 0, len(recs), 6 + len(recs) * 12)
    for r in recs:
        name_tbl += struct.pack(">HHHHHH", *r)
    name_tbl += bytes(blob)

    head_tbl = bytearray(54)
    struct.pack_into(">H", head_tbl, 18, 1000)

    maxp_tbl = struct.pack(">IH", 0x00005000, 128)

    os2_tbl = bytearray(78)
    struct.pack_into(">H", os2_tbl, 4, 500)
    struct.pack_into(">H", os2_tbl, 62, 0x40)

    # fvar with 1 wght axis (100..900, default 400)
    fvar_hdr = struct.pack(">HHHHHHHI", 1, 0, 16, 2, 1, 20, 0, 0)[:16]
    fvar_axis = struct.pack(">4siiiHH", b"wght", 100 * 65536, 400 * 65536, 900 * 65536, 0, 256)
    fvar_tbl = fvar_hdr + fvar_axis

    tables = {
        b"OS/2": bytes(os2_tbl),
        b"fvar": fvar_tbl,
        b"head": bytes(head_tbl),
        b"maxp": maxp_tbl,
        b"name": name_tbl,
    }
    tags = sorted(tables.keys())
    num = len(tags)
    hdr = struct.pack(">4sHHHH", b"OTTO", num, 64, 2, num * 16 - 64)
    offset = 12 + num * 16
    directory = bytearray()
    body = bytearray()
    for t in tags:
        d = tables[t]
        p = pad4(d)
        directory.extend(struct.pack(">4sIII", t, csum(d), offset, len(d)))
        body.extend(p)
        offset += len(p)
    dest.write_bytes(bytes(hdr + directory + body))


def run_selftest() -> int:
    with tempfile.TemporaryDirectory(prefix="font-specimen-selftest-") as tmp:
        root = Path(tmp)
        font_path = root / "SpecimenTest-Regular.otf"
        _build_synthetic_test_font(font_path)

        manifest_path = root / "export-manifest.json"
        manifest_data = {
            "schema_version": 1,
            "exports": [
                {
                    "exported_file": font_path.name,
                    "exported_path": str(font_path),
                    "resolved": {
                        "family": "Specimen Test",
                        "variation": "Regular",
                        "full_name": "Specimen Test Regular",
                        "family_url": "https://fonts.adobe.com/fonts/example",
                        "variable": True,
                    },
                }
            ],
        }
        manifest_path.write_text(json.dumps(manifest_data), encoding="utf-8")

        items = collect_inputs(manifest_path, [])
        if len(items) != 1:
            print("Selftest failed: manifest collection count mismatch.", file=sys.stderr)
            return EXIT_ERROR

        meta = inspect_font(items[0][0], items[0][1])
        if meta["family"] != "Specimen Test" or meta["units_per_em"] != 1000 or meta["glyph_count"] != 128:
            print(f"Selftest failed: unexpected metadata: {meta}", file=sys.stderr)
            return EXIT_ERROR
        if not meta["variable"] or not meta["axes"] or meta["axes"][0]["tag"] != "wght":
            print(f"Selftest failed: fvar axis check failed: {meta}", file=sys.stderr)
            return EXIT_ERROR

        out_html = root / "specimen.html"
        html_str = render_html([meta], out_html, "Selftest Specimen", embed=False)
        out_html.write_text(html_str, encoding="utf-8")
        if "SpecimenFont_0" not in html_str or "wght" not in html_str:
            print("Selftest failed: generated HTML missing expected markers.", file=sys.stderr)
            return EXIT_ERROR

        # Verify --embed produces a base64 data URI
        embed_html = render_html([meta], out_html, "Selftest Embedded", embed=True)
        if "data:font/otf;base64," not in embed_html:
            print("Selftest failed: --embed HTML missing base64 data URI.", file=sys.stderr)
            return EXIT_ERROR

        # Verify non-font text file named *.otf is rejected
        bogus = root / "not-a-font.otf"
        bogus.write_text("hello world", encoding="utf-8")
        try:
            inspect_font(bogus)
            print("Selftest failed: bogus text file .otf was not rejected.", file=sys.stderr)
            return EXIT_ERROR
        except ValueError:
            pass

    print("Selftest passed: manifest ingestion, SFNT/fvar inspection, --embed base64 & bogus-file rejection verified.")
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect local fonts or an adobe-font-finder manifest and build an HTML specimen sheet."
    )
    parser.add_argument("paths", nargs="*", help="Font files, directories, or export-manifest.json files.")
    parser.add_argument("--manifest", metavar="FILE", help="Path to adobe-font-finder export-manifest.json.")
    parser.add_argument("--out", metavar="HTML", help="Output HTML file path (e.g. specimen.html).")
    parser.add_argument("--title", default="Type Specimen", help="Custom title for the HTML specimen sheet.")
    parser.add_argument("--embed", action="store_true", help="Embed font binaries as base64 data URIs for a single portable HTML file.")
    parser.add_argument("--inspect", action="store_true", help="Inspect fonts only without generating HTML.")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting an existing HTML file.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output for scripts and agents.")
    parser.add_argument("--selftest", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()

    if not args.manifest and not args.paths:
        print("Error: supply --manifest <file> or one or more font files/folders.", file=sys.stderr)
        return EXIT_ERROR

    try:
        items = collect_inputs(Path(args.manifest).expanduser() if args.manifest else None, args.paths)
    except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if not items:
        print("Error: no supported font files found.", file=sys.stderr)
        return EXIT_ERROR

    inspected: List[Dict[str, Any]] = []
    for fpath, mmeta in items:
        try:
            inspected.append(inspect_font(fpath, mmeta))
        except (OSError, ValueError) as exc:
            print(f"Warning: skipped '{fpath}': {exc}", file=sys.stderr)

    if not inspected:
        print("Error: failed to inspect any valid font files.", file=sys.stderr)
        return EXIT_ERROR

    html_written: Optional[str] = None
    if args.out and not args.inspect:
        out_path = Path(args.out).expanduser()
        if out_path.exists() and not args.overwrite:
            print(
                f"Error: refusing to overwrite existing file '{out_path}'. Re-run with --overwrite.",
                file=sys.stderr,
            )
            return EXIT_ERROR
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(render_html(inspected, out_path, args.title, embed=args.embed), encoding="utf-8")
            html_written = str(out_path.resolve())
        except OSError as exc:
            print(f"Error: failed to write '{out_path}': {exc}", file=sys.stderr)
            return EXIT_ERROR

    if args.json:
        print(json.dumps({"count": len(inspected), "html_path": html_written, "fonts": inspected}, indent=2))
        return EXIT_OK

    print(f"Inspected {len(inspected)} font(s):")
    for f in inspected:
        var_note = f" [variable: {', '.join(a['tag'] for a in f['axes'])}]" if f["variable"] else ""
        print(
            f"  - {f['family']} {f['variation']} ({f['format'].upper()}, "
            f"{f['glyph_count'] or '?'} glyphs, weight {f['weight_class'] or '?'}){var_note}"
        )
    if html_written:
        print(f"Specimen HTML written: {html_written}")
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
