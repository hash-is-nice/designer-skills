#!/usr/bin/env python3
"""Clean messy Illustrator/Figma SVGs for web (viewBox, currentColor, editor
cruft removal) and audit SVGs for Blender 3D extrusion readiness.

Python 3.8+ standard library only. Strictly non-destructive on source files.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_AUDIT_FAIL = 4

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
XML_NS = "http://www.w3.org/XML/1998/namespace"

EDITOR_NS_SUBSTRINGS = (
    "inkscape.org",
    "sodipodi.sourceforge.net",
    "ns.adobe.com",
    "serif.com",
    "bohemiancoding.com",
    "figma.com",
    "purl.org/dc",
    "creativecommons.org",
    "w3.org/1999/02/22-rdf-syntax-ns",
)

EDITOR_ATTR_NAMES = {"data-name", "space", "enable-background"}
ROOT_CRUFT_ATTRS = {"version"}
SKIP_CURRENT_COLOR_CONTAINERS = {"mask", "clipPath", "filter"}
PRESERVED_PAINTS = {"none", "transparent", "currentcolor", "inherit"}
UNIT_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(px|pt|mm|cm|in)?\s*$", re.I)
UNIT_TO_PX = {"": 1.0, "px": 1.0, "pt": 96.0 / 72.0, "mm": 96.0 / 25.4, "cm": 96.0 / 2.54, "in": 96.0}
URL_REF_RE = re.compile(r"url\(\s*['\"]?#([^)'\"\s]+)['\"]?\s*\)", re.I)
CSS_DECL_RE = re.compile(r"(\b(?:fill|stroke)\s*:\s*)([^;}\n]+)", re.I)
PATH_SUBPATH_SPLIT_RE = re.compile(r"(?=[Mm])")


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _tag_ns(tag: str) -> str:
    if tag.startswith("{") and "}" in tag:
        return tag[1:].split("}", 1)[0]
    return ""


def _is_editor_ns(ns: str) -> bool:
    low = ns.lower()
    return any(sub in low for sub in EDITOR_NS_SUBSTRINGS)


def _parse_dimension_px(val: Optional[str]) -> Optional[float]:
    if not val:
        return None
    m = UNIT_RE.match(val)
    if not m:
        return None
    num = float(m.group(1))
    unit = (m.group(2) or "").lower()
    return round(num * UNIT_TO_PX.get(unit, 1.0), 4)


def _fmt_num(val: float) -> str:
    return str(int(val)) if abs(val - round(val)) < 1e-4 else f"{val:.3f}".rstrip("0").rstrip(".")


def _collect_referenced_ids(root: ET.Element) -> Set[str]:
    """Collect every ID referenced by href, xlink:href, url(#id) or <style> rules."""
    refs: Set[str] = set()
    for elem in root.iter():
        for attr, val in elem.attrib.items():
            alocal = _local_tag(attr)
            if alocal == "href" and val.strip().startswith("#"):
                refs.add(val.strip()[1:])
            for m in URL_REF_RE.finditer(val):
                refs.add(m.group(1))
        if _local_tag(elem.tag) == "style" and elem.text:
            for m in URL_REF_RE.finditer(elem.text):
                refs.add(m.group(1))
            for m in re.finditer(r"#([A-Za-z_][\w\-:.]*)\s*[{,:\s]", elem.text):
                refs.add(m.group(1))
    return refs


def _check_open_paths(root: ET.Element) -> Tuple[int, int, int]:
    """Return (total_paths_and_primitives, open_subpath_count, open_primitive_count).

    Checks each M/m subpath inside every <path> individually for a Z/z closepath,
    and also counts open <line> and <polyline> elements.
    """
    total_paths = 0
    open_subpaths = 0
    open_primitives = 0
    for elem in root.iter():
        tag = _local_tag(elem.tag)
        if tag in ("line", "polyline"):
            total_paths += 1
            open_primitives += 1
            continue
        if tag != "path":
            continue
        d = (elem.attrib.get("d") or "").strip()
        if not d:
            continue
        total_paths += 1
        subpaths = [seg.strip() for seg in PATH_SUBPATH_SPLIT_RE.split(d) if seg.strip()]
        if not subpaths:
            continue
        for seg in subpaths:
            if "z" not in seg.lower():
                open_subpaths += 1
    return (total_paths, open_subpaths, open_primitives)


def audit_svg(root: ET.Element, blender_mode: bool = False) -> Dict[str, Any]:
    """Inspect an SVG DOM for web and Blender 3D extrusion pitfalls."""
    findings: List[Dict[str, str]] = []
    viewbox = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    width = root.attrib.get("width")
    height = root.attrib.get("height")

    if not viewbox:
        findings.append(
            {
                "severity": "WARN",
                "code": "MISSING_VIEWBOX",
                "message": "Root <svg> has no viewBox attribute (needed for responsive scaling and predictable imports).",
            }
        )

    text_count = 0
    stroke_count = 0
    effect_tags: Dict[str, int] = {}
    transform_count = 0
    raster_count = 0
    editor_nodes = 0

    for elem in root.iter():
        ns = _tag_ns(elem.tag)
        tag = _local_tag(elem.tag)
        if _is_editor_ns(ns) or tag == "metadata":
            editor_nodes += 1
        if tag in ("text", "tspan"):
            text_count += 1
        if tag == "image":
            raster_count += 1
        if tag in ("clipPath", "mask", "filter", "linearGradient", "radialGradient"):
            effect_tags[tag] = effect_tags.get(tag, 0) + 1
        if elem.attrib.get("transform"):
            transform_count += 1
        stroke_val = (elem.attrib.get("stroke") or "").strip().lower()
        style_val = (elem.attrib.get("style") or "").lower()
        if (stroke_val and stroke_val not in ("none", "transparent")) or (
            "stroke:" in style_val and "stroke:none" not in style_val.replace(" ", "")
        ):
            stroke_count += 1
        if tag == "style" and elem.text:
            low_css = elem.text.lower().replace(" ", "")
            if "stroke:" in low_css and "stroke:none" not in low_css:
                stroke_count += 1

    total_paths, open_subpaths, open_primitives = _check_open_paths(root)
    open_total = open_subpaths + open_primitives

    if editor_nodes:
        findings.append(
            {
                "severity": "INFO",
                "code": "EDITOR_METADATA",
                "message": f"Found {editor_nodes} editor/metadata node(s) that can be stripped cleanly.",
            }
        )

    if text_count:
        findings.append(
            {
                "severity": "FAIL" if blender_mode else "WARN",
                "code": "LIVE_TEXT",
                "message": f"Found {text_count} live <text>/<tspan> node(s). Convert type to outlines before Blender import or icon export.",
            }
        )

    if raster_count:
        findings.append(
            {
                "severity": "FAIL" if blender_mode else "WARN",
                "code": "EMBEDDED_RASTER",
                "message": f"Found {raster_count} embedded <image> raster element(s); not pure vector.",
            }
        )

    if blender_mode:
        if open_total:
            findings.append(
                {
                    "severity": "WARN",
                    "code": "OPEN_PATHS",
                    "message": (
                        f"Found {open_subpaths} open <path> subpath(s) and {open_primitives} open <line>/<polyline> "
                        f"element(s); open curves extrude hollow in Blender."
                    ),
                }
            )
        if stroke_count:
            findings.append(
                {
                    "severity": "WARN",
                    "code": "UNEXPANDED_STROKES",
                    "message": f"Found {stroke_count} stroked element(s)/rule(s). Blender ignores stroke width; run Object > Path > Outline Stroke first.",
                }
            )
        if effect_tags:
            summary = ", ".join(f"{k}({v})" for k, v in sorted(effect_tags.items()))
            findings.append(
                {
                    "severity": "WARN",
                    "code": "BLENDER_IGNORED_EFFECTS",
                    "message": f"Blender's SVG importer ignores masks/clips/filters/gradients: {summary}.",
                }
            )
        if transform_count:
            findings.append(
                {
                    "severity": "INFO",
                    "code": "NESTED_TRANSFORMS",
                    "message": f"Found {transform_count} transform attribute(s); flattening transforms avoids offset surprises in Blender.",
                }
            )

    status = "PASS"
    if any(f["severity"] == "FAIL" for f in findings):
        status = "FAIL"
    elif any(f["severity"] == "WARN" for f in findings):
        status = "WARN"

    return {
        "status": status,
        "blender_mode": blender_mode,
        "viewBox": viewbox,
        "width": width,
        "height": height,
        "total_paths": total_paths,
        "open_paths": open_total,
        "open_subpaths": open_subpaths,
        "open_primitives": open_primitives,
        "live_text_nodes": text_count,
        "stroked_elements": stroke_count,
        "findings": findings,
    }


def _rewrite_style_current_color(style: str) -> str:
    def repl(m: re.Match) -> str:
        prefix = m.group(1)
        raw_val = m.group(2).strip()
        important = ""
        val_check = raw_val
        if val_check.lower().endswith("!important"):
            val_check = val_check[:-10].strip()
            important = " !important"
        low = val_check.lower()
        if low in PRESERVED_PAINTS or low.startswith("url("):
            return m.group(0)
        return f"{prefix}currentColor{important}"

    return CSS_DECL_RE.sub(repl, style)


def clean_svg(
    raw_text: str,
    current_color: bool = False,
    responsive: bool = False,
    strip_ids: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    """Strip editor cruft, normalise viewBox, optionally apply currentColor and responsive mode."""
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)

    root = ET.fromstring(raw_text)
    actions: List[str] = []
    referenced_ids = _collect_referenced_ids(root) if strip_ids else set()

    # 1. Ensure viewBox exists if width & height are numeric
    if "viewBox" not in root.attrib and "viewbox" not in root.attrib:
        w = _parse_dimension_px(root.attrib.get("width"))
        h = _parse_dimension_px(root.attrib.get("height"))
        if w and h:
            root.set("viewBox", f"0 0 {_fmt_num(w)} {_fmt_num(h)}")
            actions.append(f"Added viewBox='0 0 {_fmt_num(w)} {_fmt_num(h)}'")

    if responsive and ("viewBox" in root.attrib or "viewbox" in root.attrib):
        removed = False
        for dim in ("width", "height"):
            if dim in root.attrib:
                del root.attrib[dim]
                removed = True
        if removed:
            actions.append("Removed hardcoded width/height for responsive web scaling")

    # Remove redundant root-only Illustrator attributes (x="0px", y="0px", version="1.1")
    removed_nodes = 0
    removed_attrs = 0
    for r_attr in list(root.attrib.keys()):
        alocal = _local_tag(r_attr)
        if alocal in ROOT_CRUFT_ATTRS:
            del root.attrib[r_attr]
            removed_attrs += 1
        elif alocal in ("x", "y"):
            dim_val = _parse_dimension_px(root.attrib[r_attr])
            if dim_val == 0.0:
                del root.attrib[r_attr]
                removed_attrs += 1

    # 2. Prune editor nodes and attributes recursively
    def prune(parent: ET.Element, inside_skip_cc: bool = False) -> None:
        nonlocal removed_nodes, removed_attrs
        plocal = _local_tag(parent.tag)
        skip_cc = inside_skip_cc or (plocal in SKIP_CURRENT_COLOR_CONTAINERS)

        for attr in list(parent.attrib.keys()):
            ans = _tag_ns(attr)
            alocal = _local_tag(attr)
            if _is_editor_ns(ans) or alocal in EDITOR_ATTR_NAMES or (ans == XML_NS and alocal == "space"):
                del parent.attrib[attr]
                removed_attrs += 1
            elif strip_ids and alocal == "id":
                elem_id = parent.attrib[attr]
                if elem_id not in referenced_ids and plocal not in (
                    "clipPath",
                    "mask",
                    "linearGradient",
                    "radialGradient",
                    "filter",
                    "symbol",
                ):
                    del parent.attrib[attr]
                    removed_attrs += 1

        if current_color and not skip_cc:
            for paint_attr in ("fill", "stroke"):
                if paint_attr in parent.attrib:
                    val = parent.attrib[paint_attr].strip()
                    if val.lower() not in PRESERVED_PAINTS and not val.lower().startswith("url("):
                        parent.set(paint_attr, "currentColor")
            if "style" in parent.attrib:
                parent.set("style", _rewrite_style_current_color(parent.attrib["style"]))
            if plocal == "style" and parent.text:
                parent.text = _rewrite_style_current_color(parent.text)

        for child in list(parent):
            cns = _tag_ns(child.tag)
            clocal = _local_tag(child.tag)
            if _is_editor_ns(cns) or clocal == "metadata":
                parent.remove(child)
                removed_nodes += 1
                continue
            prune(child, inside_skip_cc=skip_cc)
            if clocal in ("g", "defs") and len(child) == 0 and not (child.text and child.text.strip()):
                parent.remove(child)
                removed_nodes += 1

    prune(root)

    if removed_nodes:
        actions.append(f"Removed {removed_nodes} editor/empty node(s)")
    if removed_attrs:
        actions.append(f"Removed {removed_attrs} editor/redundant attribute(s)")
    if current_color:
        actions.append("Converted hardcoded fills/strokes (and <style> rules outside masks) to currentColor")

    cleaned_xml = ET.tostring(root, encoding="unicode")
    cleaned_xml = re.sub(r"\n\s*\n+", "\n", cleaned_xml).strip() + "\n"
    return cleaned_xml, {"actions": actions}


def run_selftest() -> int:
    sample_svg = """<?xml version="1.0" encoding="utf-8"?>
<!-- Generator: Adobe Illustrator 28.0, SVG Export Plug-In -->
<svg xmlns="http://www.w3.org/2000/svg"
     xmlns:xlink="http://www.w3.org/1999/xlink"
     xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
     version="1.1" x="0px" y="0px" xml:space="preserve" enable-background="new 0 0 120 80"
     width="120px" height="80px" data-name="Layer 1">
  <style type="text/css">.st0{fill:#FF0000;stroke:#00FF00;}</style>
  <metadata><info>cruft</info></metadata>
  <defs>
    <path id="reused" d="M0 0 L10 0 L10 10 Z" />
    <mask id="m1"><rect width="120" height="80" fill="#ffffff" /></mask>
  </defs>
  <g id="unused-group" inkscape:label="Main">
    <path d="M10 10 L50 10 L50 50 Z M60 10 L110 10 L110 70" class="st0" />
    <polyline points="0,0 10,10 20,0" fill="none" stroke="#000" />
    <use xlink:href="#reused" />
    <text x="10" y="40">Live text</text>
  </g>
  <g></g>
</svg>
"""
    with tempfile.TemporaryDirectory(prefix="svg-prep-selftest-") as tmp:
        root_dir = Path(tmp)
        in_svg = root_dir / "messy.svg"
        out_svg = root_dir / "clean.svg"
        in_svg.write_text(sample_svg, encoding="utf-8")

        dom = ET.fromstring(sample_svg)
        audit = audit_svg(dom, blender_mode=True)
        codes = {f["code"] for f in audit["findings"]}
        for required in ("MISSING_VIEWBOX", "LIVE_TEXT", "OPEN_PATHS", "UNEXPANDED_STROKES"):
            if required not in codes:
                print(f"Selftest failed: expected audit code {required}, got {codes}", file=sys.stderr)
                return EXIT_ERROR
        if audit["open_subpaths"] != 1 or audit["open_primitives"] != 1:
            print(f"Selftest failed: expected 1 open subpath + 1 polyline, got {audit}", file=sys.stderr)
            return EXIT_ERROR

        cleaned, _info = clean_svg(sample_svg, current_color=True, responsive=True, strip_ids=True)
        out_svg.write_text(cleaned, encoding="utf-8")
        if 'viewBox="0 0 120 80"' not in cleaned:
            print(f"Selftest failed: missing synthesised viewBox in {cleaned}", file=sys.stderr)
            return EXIT_ERROR
        if ".st0{fill:currentColor;stroke:currentColor;}" not in cleaned:
            print(f"Selftest failed: <style> rule not converted to currentColor: {cleaned}", file=sys.stderr)
            return EXIT_ERROR
        if 'fill="#ffffff"' not in cleaned:
            print(f"Selftest failed: <mask> fill was wrongly altered: {cleaned}", file=sys.stderr)
            return EXIT_ERROR
        if 'id="reused"' not in cleaned or 'id="unused-group"' in cleaned:
            print(f"Selftest failed: --strip-ids mishandled referenced vs unreferenced IDs: {cleaned}", file=sys.stderr)
            return EXIT_ERROR
        for cruft in ("Adobe Illustrator", "metadata", 'x="0px"', 'version="1.1"', "enable-background", "space="):
            if cruft in cleaned:
                print(f"Selftest failed: leftover cruft {cruft!r} in {cleaned}", file=sys.stderr)
                return EXIT_ERROR

        # Verify non-zero exit code on FAIL
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc_fail = main([str(in_svg), "--blender", "--audit", "--json"])
        if rc_fail != EXIT_AUDIT_FAIL:
            print(f"Selftest failed: expected exit {EXIT_AUDIT_FAIL} on FAIL audit, got {rc_fail}", file=sys.stderr)
            return EXIT_ERROR

    print(
        "Selftest passed: per-subpath & polyline audit, <style> currentColor, <mask> safety, "
        "referenced ID preservation, cruft stripping & FAIL exit code (4) verified."
    )
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Clean Illustrator/Figma SVGs for web and audit them for Blender 3D extrusion."
    )
    parser.add_argument("input", nargs="?", help="Path to source .svg file.")
    parser.add_argument("--out", metavar="SVG", help="Write cleaned SVG to this path (never overwrites source).")
    parser.add_argument("--current-color", action="store_true", help="Replace fills/strokes and <style> rules with currentColor (skips masks/clips).")
    parser.add_argument("--responsive", action="store_true", help="Remove hardcoded width/height after ensuring viewBox.")
    parser.add_argument("--strip-ids", action="store_true", help="Remove unreferenced IDs on shapes and groups.")
    parser.add_argument("--blender", action="store_true", help="Include Blender 3D SVG import readiness checks (exits 4 on FAIL).")
    parser.add_argument("--audit", action="store_true", help="Audit only (no output file written; exits 4 on FAIL).")
    parser.add_argument("--overwrite", action="store_true", help="Allow overwriting an existing --out file.")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output.")
    parser.add_argument("--selftest", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()

    if not args.input:
        print("Error: provide an input SVG file path.", file=sys.stderr)
        return EXIT_ERROR

    in_path = Path(args.input).expanduser()
    if not in_path.is_file():
        print(f"Error: input file not found: '{in_path}'.", file=sys.stderr)
        return EXIT_ERROR

    try:
        raw_text = in_path.read_text(encoding="utf-8")
        dom = ET.fromstring(raw_text)
    except (OSError, ET.ParseError) as exc:
        print(f"Error: could not parse SVG '{in_path}': {exc}", file=sys.stderr)
        return EXIT_ERROR

    audit = audit_svg(dom, blender_mode=args.blender)
    before_bytes = len(raw_text.encode("utf-8"))
    out_written: Optional[str] = None
    clean_meta: Optional[Dict[str, Any]] = None

    if args.out and not args.audit:
        out_path = Path(args.out).expanduser()
        if out_path.resolve() == in_path.resolve():
            print("Error: refusing to overwrite source SVG in place; choose a separate --out path.", file=sys.stderr)
            return EXIT_ERROR
        if out_path.exists() and not args.overwrite:
            print(f"Error: refusing to overwrite '{out_path}'. Re-run with --overwrite.", file=sys.stderr)
            return EXIT_ERROR
        try:
            cleaned_xml, meta = clean_svg(
                raw_text,
                current_color=args.current_color,
                responsive=args.responsive,
                strip_ids=args.strip_ids,
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(cleaned_xml, encoding="utf-8")
            after_bytes = len(cleaned_xml.encode("utf-8"))
            saved_pct = round(((before_bytes - after_bytes) / before_bytes) * 100.0, 1) if before_bytes else 0.0
            clean_meta = {
                "before_bytes": before_bytes,
                "after_bytes": after_bytes,
                "saved_pct": saved_pct,
                "actions": meta["actions"],
            }
            out_written = str(out_path.resolve())
        except OSError as exc:
            print(f"Error: failed writing '{out_path}': {exc}", file=sys.stderr)
            return EXIT_ERROR

    result = {
        "input": str(in_path.resolve()),
        "output": out_written,
        "audit": audit,
        "clean": clean_meta,
    }

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"SVG audit ({audit['status']}): {in_path.name} ({audit['total_paths']} path(s), {audit['open_paths']} open)")
        for f in audit["findings"]:
            print(f"  [{f['severity']}] {f['code']}: {f['message']}")
        if not audit["findings"]:
            print("  All checks clear.")
        if clean_meta and out_written:
            print(
                f"Cleaned SVG written: {out_written} "
                f"({clean_meta['before_bytes']} B -> {clean_meta['after_bytes']} B, {clean_meta['saved_pct']}% saved)"
            )

    if (args.audit or args.blender) and audit["status"] == "FAIL":
        return EXIT_AUDIT_FAIL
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
