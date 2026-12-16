#!/usr/bin/env python3
"""Print preflight checker for PDFs: inspects page size & bleed, CMYK vs RGB
colour spaces, spot inks, image DPI, embedded fonts and overprint flags.

Python 3.8+ standard library only. Strictly read-only on input PDFs.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import html
import io
import json
import re
import shutil
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_PREFLIGHT_FAIL = 4

PT_TO_MM = 25.4 / 72.0
PT_TO_IN = 1.0 / 72.0

OBJ_RE = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)endobj", re.S)
STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\n?endstream", re.S)
BOX_TEMPLATE = r"/{box}\s*\[\s*([\-0-9.]+)\s+([\-0-9.]+)\s+([\-0-9.]+)\s+([\-0-9.]+)\s*\]"
SEPARATION_RE = re.compile(rb"/Separation\s*/([^\s/\[\]<>()]+)")
RGB_OP_RE = re.compile(rb"(?:^|\s)([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+(?:rg|RG)(?:\s|$)")
CM_DO_RE = re.compile(
    rb"([\-0-9.]+)\s+([\-0-9.]+)\s+([\-0-9.]+)\s+([\-0-9.]+)\s+([\-0-9.]+)\s+([\-0-9.]+)\s+cm\b[^Q]{0,120}?/([^\s/]+)\s+Do\b",
    re.S,
)


def _decode_pdf_name(raw: bytes) -> str:
    def repl(m: re.Match) -> bytes:
        return bytes([int(m.group(1), 16)])

    decoded = re.sub(rb"#([0-9A-Fa-f]{2})", repl, raw)
    return decoded.decode("utf-8", errors="replace")


def _extract_box(blob: bytes, box_name: str) -> Optional[Tuple[float, float, float, float]]:
    m = re.search(BOX_TEMPLATE.format(box=box_name).encode("ascii"), blob)
    if not m:
        return None
    return tuple(float(m.group(i)) for i in range(1, 5))  # type: ignore[return-value]


def _box_dims_mm(box: Tuple[float, float, float, float]) -> Tuple[float, float]:
    w_pt = abs(box[2] - box[0])
    h_pt = abs(box[3] - box[1])
    return (round(w_pt * PT_TO_MM, 2), round(h_pt * PT_TO_MM, 2))


def _maybe_decompress_streams(raw: bytes) -> List[bytes]:
    """Return list of decoded stream byte payloads (FlateDecode or uncompressed)."""
    streams: List[bytes] = []
    for obj_m in OBJ_RE.finditer(raw):
        body = obj_m.group(3)
        sm = STREAM_RE.search(body)
        if not sm:
            continue
        dict_part = body[: sm.start()]
        stream_data = sm.group(1)
        # Skip binary image pixel streams & embedded font streams for content scanning
        if b"/Subtype /Image" in dict_part or b"/Subtype/Image" in dict_part:
            continue
        if b"/FlateDecode" in dict_part:
            try:
                streams.append(zlib.decompress(stream_data))
            except zlib.error:
                continue
        elif b"/Filter" not in dict_part:
            streams.append(stream_data)
    return streams


def inspect_pdf(
    pdf_path: Path,
    min_dpi: float = 300.0,
    min_bleed_mm: float = 3.0,
    allow_rgb: bool = False,
) -> Dict[str, Any]:
    data = pdf_path.read_bytes()
    header_m = re.match(rb"%PDF-(\d+\.\d+)", data[:32])
    if not header_m:
        raise ValueError(f"'{pdf_path}' does not appear to be a valid PDF file.")

    pdf_version = header_m.group(1).decode("ascii")
    encrypted = bool(re.search(rb"/Encrypt\b", data))

    objects: Dict[int, bytes] = {}
    for m in OBJ_RE.finditer(data):
        obj_num = int(m.group(1))
        objects[obj_num] = m.group(3)

    # Also expand PDF 1.5+ ObjStm (object streams) if present
    for body in list(objects.values()):
        if b"/Type /ObjStm" in body or b"/Type/ObjStm" in body:
            sm = STREAM_RE.search(body)
            if sm and b"/FlateDecode" in body[: sm.start()]:
                try:
                    decompressed = zlib.decompress(sm.group(1))
                    first_m = re.search(rb"/First\s+(\d+)", body[: sm.start()])
                    n_m = re.search(rb"/N\s+(\d+)", body[: sm.start()])
                    if first_m and n_m:
                        first = int(first_m.group(1))
                        n_objs = int(n_m.group(1))
                        hdr_tokens = decompressed[:first].split()
                        pairs = []
                        for i in range(0, min(len(hdr_tokens) - 1, n_objs * 2), 2):
                            pairs.append((int(hdr_tokens[i]), int(hdr_tokens[i + 1])))
                        payload = decompressed[first:]
                        for idx, (oid, off) in enumerate(pairs):
                            end_off = pairs[idx + 1][1] if idx + 1 < len(pairs) else len(payload)
                            objects[oid] = payload[off:end_off]
                except Exception:
                    pass

    # Detect inherited MediaBox on /Type /Pages
    inherited_media: Optional[Tuple[float, float, float, float]] = None
    for body in objects.values():
        if re.search(rb"/Type\s*/Pages\b", body):
            mb = _extract_box(body, "MediaBox")
            if mb:
                inherited_media = mb
                break

    # 1. Pages & Bleed
    pages: List[Dict[str, Any]] = []
    for oid, body in sorted(objects.items()):
        if not re.search(rb"/Type\s*/Page\b(?!s)", body):
            continue
        media = _extract_box(body, "MediaBox") or inherited_media
        trim = _extract_box(body, "TrimBox")
        bleed = _extract_box(body, "BleedBox")
        crop = _extract_box(body, "CropBox")

        bleed_sides_mm: Optional[Dict[str, float]] = None
        min_side_bleed: Optional[float] = None
        outer = bleed or media
        if trim and outer:
            left = round((trim[0] - outer[0]) * PT_TO_MM, 2)
            bottom = round((trim[1] - outer[1]) * PT_TO_MM, 2)
            right = round((outer[2] - trim[2]) * PT_TO_MM, 2)
            top = round((outer[3] - trim[3]) * PT_TO_MM, 2)
            bleed_sides_mm = {"left": left, "bottom": bottom, "right": right, "top": top}
            min_side_bleed = min(left, bottom, right, top)

        ref_box = trim or media
        dims_mm = _box_dims_mm(ref_box) if ref_box else None
        pages.append(
            {
                "object_id": oid,
                "trim_mm": list(dims_mm) if dims_mm else None,
                "has_trim_box": trim is not None,
                "has_bleed_box": bleed is not None,
                "bleed_mm": bleed_sides_mm,
                "min_bleed_mm": min_side_bleed,
                "has_crop_box": crop is not None,
            }
        )

    # 2. Content streams -> RGB operators + CTM image placement sizes
    streams = _maybe_decompress_streams(data)
    rgb_stream_ops = 0
    placed_image_pts: Dict[str, Tuple[float, float]] = {}
    for st in streams:
        rgb_stream_ops += len(RGB_OP_RE.findall(st))
        for cm_m in CM_DO_RE.finditer(st):
            a, b, c, d = (float(cm_m.group(i)) for i in range(1, 5))
            xname = cm_m.group(7).decode("ascii", errors="replace")
            w_pt = (a * a + b * b) ** 0.5
            h_pt = (c * c + d * d) ** 0.5
            if w_pt > 0 and h_pt > 0:
                prev = placed_image_pts.get(xname)
                if prev is None or (w_pt * h_pt > prev[0] * prev[1]):
                    placed_image_pts[xname] = (w_pt, h_pt)

    # Build XObject name -> object ID map from page resources
    xobj_name_to_id: Dict[int, str] = {}
    for body in objects.values():
        xobj_m = re.search(rb"/XObject\s*<<(.*?)>>", body, re.S)
        if xobj_m:
            for nm in re.finditer(rb"/([^\s/]+)\s+(\d+)\s+0\s+R", xobj_m.group(1)):
                xobj_name_to_id[int(nm.group(2))] = nm.group(1).decode("ascii", errors="replace")

    # 3. Colour spaces & Spot inks
    color_spaces: Set[str] = set()
    spot_inks: Set[str] = set()
    overprint_detected = False
    transparency_detected = False

    for body in objects.values():
        dict_only = body.split(b"stream", 1)[0]
        for cs in (b"DeviceCMYK", b"DeviceRGB", b"DeviceGray", b"ICCBased", b"DeviceN", b"Lab"):
            if b"/" + cs in dict_only:
                color_spaces.add(cs.decode("ascii"))
        for sep_m in SEPARATION_RE.finditer(dict_only):
            ink = _decode_pdf_name(sep_m.group(1))
            if ink not in ("All", "None"):
                spot_inks.add(ink)
        if re.search(rb"/OP\s+true|/op\s+true|/OPM\s+1", dict_only):
            overprint_detected = True
        if re.search(rb"/SMask\s+(?!\/None)|/ca\s+0\.[0-9]+|/CA\s+0\.[0-9]+", dict_only):
            transparency_detected = True

    # 4. Images & DPI
    default_page_in = (8.27, 11.69)  # A4 fallback if MediaBox missing
    if pages and pages[0].get("trim_mm"):
        default_page_in = (pages[0]["trim_mm"][0] / 25.4, pages[0]["trim_mm"][1] / 25.4)

    images: List[Dict[str, Any]] = []
    for oid, body in sorted(objects.items()):
        dict_part = body.split(b"stream", 1)[0]
        if not re.search(rb"/Subtype\s*/Image\b", dict_part):
            continue
        w_m = re.search(rb"/Width\s+(\d+)", dict_part)
        h_m = re.search(rb"/Height\s+(\d+)", dict_part)
        if not w_m or not h_m:
            continue
        px_w, px_h = int(w_m.group(1)), int(h_m.group(1))
        cs_name = "Unknown"
        for cs in ("DeviceCMYK", "DeviceRGB", "DeviceGray", "ICCBased", "Indexed", "Separation"):
            if ("/" + cs).encode("ascii") in dict_part:
                cs_name = cs
                break
        xname = xobj_name_to_id.get(oid)
        if xname and xname in placed_image_pts:
            pw_in = placed_image_pts[xname][0] * PT_TO_IN
            ph_in = placed_image_pts[xname][1] * PT_TO_IN
            dpi_basis = "placed_ctm"
        else:
            pw_in, ph_in = default_page_in
            dpi_basis = "full_page_estimate"

        eff_dpi = round(min(px_w / max(pw_in, 0.01), px_h / max(ph_in, 0.01)), 1)
        images.append(
            {
                "object_id": oid,
                "name": xname or f"obj-{oid}",
                "width_px": px_w,
                "height_px": px_h,
                "color_space": cs_name,
                "effective_dpi": eff_dpi,
                "dpi_basis": dpi_basis,
                "low_dpi": eff_dpi < min_dpi,
            }
        )

    # 5. Fonts & Embedding
    descriptors_embedded: Dict[int, bool] = {}
    for oid, body in objects.items():
        dict_part = body.split(b"stream", 1)[0]
        if re.search(rb"/Type\s*/FontDescriptor\b", dict_part):
            has_stream = bool(re.search(rb"/FontFile[23]?\s+\d+\s+0\s+R", dict_part))
            descriptors_embedded[oid] = has_stream

    fonts: List[Dict[str, Any]] = []
    seen_fonts: Set[Tuple[str, bool]] = set()
    for oid, body in sorted(objects.items()):
        dict_part = body.split(b"stream", 1)[0]
        if not re.search(rb"/Type\s*/Font\b", dict_part):
            continue
        subtype_m = re.search(rb"/Subtype\s*/([^\s/\[\]<>()]+)", dict_part)
        subtype = subtype_m.group(1).decode("ascii", errors="replace") if subtype_m else "Unknown"
        # Skip parent Type0 container if it delegates to DescendantFonts
        if subtype == "Type0" and b"/DescendantFonts" in dict_part:
            continue
        bf_m = re.search(rb"/BaseFont\s*/([^\s/\[\]<>()]+)", dict_part)
        base_font = _decode_pdf_name(bf_m.group(1)) if bf_m else f"Font-{oid}"
        if subtype == "Type3":
            embedded = True
        else:
            fd_m = re.search(rb"/FontDescriptor\s+(\d+)\s+0\s+R", dict_part)
            if fd_m:
                embedded = descriptors_embedded.get(int(fd_m.group(1)), False)
            else:
                embedded = bool(re.search(rb"/FontFile[23]?", dict_part))
        key = (base_font, embedded)
        if key not in seen_fonts:
            seen_fonts.add(key)
            fonts.append(
                {
                    "object_id": oid,
                    "base_font": base_font,
                    "subtype": subtype,
                    "embedded": embedded,
                }
            )

    # 6. Compile structured findings
    checks: List[Dict[str, str]] = []
    if encrypted:
        hint = "Run 'qpdf --decrypt' first" if shutil.which("qpdf") else "Export an unencrypted PDF/X-4 from Illustrator/InDesign"
        checks.append(
            {
                "severity": "FAIL",
                "code": "ENCRYPTED_PDF",
                "message": f"PDF is encrypted; streams cannot be reliably inspected. {hint}.",
            }
        )

    if not pages:
        checks.append(
            {
                "severity": "WARN",
                "code": "NO_PAGES_PARSED",
                "message": "No standard /Type /Page objects found (compressed cross-reference stream or unusual PDF).",
            }
        )
    else:
        missing_trim = [p for p in pages if not p["has_trim_box"]]
        low_bleed = [p for p in pages if p["min_bleed_mm"] is not None and p["min_bleed_mm"] < min_bleed_mm]
        if missing_trim:
            checks.append(
                {
                    "severity": "WARN",
                    "code": "NO_BLEED",
                    "message": f"{len(missing_trim)}/{len(pages)} page(s) lack a /TrimBox; bleed cannot be verified (export with bleed marks/settings).",
                }
            )
        elif low_bleed:
            worst = min(p["min_bleed_mm"] for p in low_bleed if p["min_bleed_mm"] is not None)
            checks.append(
                {
                    "severity": "FAIL",
                    "code": "INSUFFICIENT_BLEED",
                    "message": f"{len(low_bleed)}/{len(pages)} page(s) have bleed below {min_bleed_mm} mm (minimum found: {worst} mm).",
                }
            )

    has_rgb = "DeviceRGB" in color_spaces or rgb_stream_ops > 0
    if has_rgb and not allow_rgb:
        checks.append(
            {
                "severity": "FAIL",
                "code": "RGB_COLOR_DETECTED",
                "message": f"RGB colour detected (DeviceRGB={'yes' if 'DeviceRGB' in color_spaces else 'no'}, RGB drawing ops={rgb_stream_ops}). Convert to CMYK for print.",
            }
        )

    low_dpi_imgs = [im for im in images if im["low_dpi"]]
    if low_dpi_imgs:
        worst_img = min(low_dpi_imgs, key=lambda x: x["effective_dpi"])
        checks.append(
            {
                "severity": "FAIL",
                "code": "LOW_DPI_IMAGE",
                "message": f"{len(low_dpi_imgs)}/{len(images)} image(s) below {min_dpi} DPI (lowest: {worst_img['name']} at ~{worst_img['effective_dpi']} DPI, {worst_img['dpi_basis']}).",
            }
        )

    unembedded_fonts = [f for f in fonts if not f["embedded"]]
    if unembedded_fonts:
        names = ", ".join(f["base_font"] for f in unembedded_fonts[:5])
        checks.append(
            {
                "severity": "FAIL",
                "code": "UNEMBEDDED_FONT",
                "message": f"{len(unembedded_fonts)} unembedded font(s): {names}. Embed all fonts or outline type.",
            }
        )

    if spot_inks:
        checks.append(
            {
                "severity": "INFO",
                "code": "SPOT_INKS_PRESENT",
                "message": f"Spot/Separation ink(s) detected: {', '.join(sorted(spot_inks))}. Confirm with printer whether these stay spot or convert to CMYK.",
            }
        )

    if overprint_detected:
        checks.append(
            {
                "severity": "INFO",
                "code": "OVERPRINT_ACTIVE",
                "message": "Overprint settings (/OP, /op or /OPM) are active; verify with Overprint Preview.",
            }
        )

    status = "PASS"
    if any(c["severity"] == "FAIL" for c in checks):
        status = "FAIL"
    elif any(c["severity"] == "WARN" for c in checks):
        status = "WARN"

    return {
        "file": str(pdf_path.resolve()),
        "pdf_version": pdf_version,
        "encrypted": encrypted,
        "status": status,
        "thresholds": {"min_dpi": min_dpi, "min_bleed_mm": min_bleed_mm, "allow_rgb": allow_rgb},
        "page_count": len(pages),
        "pages": pages,
        "color_spaces": sorted(color_spaces),
        "rgb_stream_ops": rgb_stream_ops,
        "spot_inks": sorted(spot_inks),
        "overprint_detected": overprint_detected,
        "transparency_detected": transparency_detected,
        "images": images,
        "fonts": fonts,
        "checks": checks,
    }


def render_html_report(rep: Dict[str, Any]) -> str:
    status_cls = rep["status"].lower()
    rows = []
    for c in rep["checks"]:
        rows.append(
            f'<tr><td><span class="badge {c["severity"].lower()}">{c["severity"]}</span></td>'
            f'<td><code>{html.escape(c["code"])}</code></td><td>{html.escape(c["message"])}</td></tr>'
        )
    if not rows:
        rows.append('<tr><td><span class="badge pass">PASS</span></td><td><code>ALL_CLEAR</code></td><td>All print preflight checks passed.</td></tr>')
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Print Preflight — {html.escape(Path(rep['file']).name)}</title>
<style>
  :root {{ --bg:#0b0d0c; --surface:#121614; --border:#222a25; --text:#edf2ee; --muted:#8a998f; --accent:#3ddc84; }}
  body {{ margin:0; padding:32px; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
  main {{ max-width:960px; margin:0 auto; display:grid; gap:20px; }}
  .head {{ display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--border); padding-bottom:16px; }}
  .badge {{ font-family:ui-monospace,monospace; font-size:12px; padding:4px 10px; border-radius:4px; }}
  .pass {{ background:#123822; color:#4ee890; }}
  .warn {{ background:#3b2f10; color:#f2c94c; }}
  .fail {{ background:#3d1619; color:#ff7b82; }}
  .info {{ background:#182738; color:#7cc0ff; }}
  .stats {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; }}
  .stat {{ background:var(--surface); border:1px solid var(--border); border-radius:8px; padding:14px; }}
  .stat small {{ color:var(--muted); display:block; font-size:11px; text-transform:uppercase; }}
  .stat strong {{ font-size:18px; }}
  table {{ width:100%; border-collapse:collapse; background:var(--surface); border:1px solid var(--border); }}
  th,td {{ padding:10px 14px; border-bottom:1px solid var(--border); text-align:left; font-size:13px; }}
  th {{ color:var(--muted); }}
</style>
</head>
<body>
<main>
  <div class="head">
    <div><h1 style="margin:0 0 4px">{html.escape(Path(rep['file']).name)}</h1><div style="color:var(--muted);font-size:12px">PDF {rep['pdf_version']} · Checked {ts}</div></div>
    <span class="badge {status_cls}" style="font-size:15px">{rep['status']}</span>
  </div>
  <div class="stats">
    <div class="stat"><small>Pages</small><strong>{rep['page_count']}</strong></div>
    <div class="stat"><small>Colour Spaces</small><strong>{html.escape(', '.join(rep['color_spaces']) or 'None')}</strong></div>
    <div class="stat"><small>Images</small><strong>{len(rep['images'])}</strong></div>
    <div class="stat"><small>Fonts</small><strong>{len(rep['fonts'])}</strong></div>
  </div>
  <table>
    <thead><tr><th>Severity</th><th>Check</th><th>Details</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
</main>
</body>
</html>
"""


def _build_test_pdf(dest: Path, good: bool) -> None:
    """Write a minimal valid PDF for self-testing (either clean CMYK+bleed or broken RGB/low-DPI)."""
    if good:
        # A4 (595.28 x 841.89 pt) + 3mm bleed (8.504 pt) on all sides
        page_dict = (
            b"<< /Type /Page /MediaBox [0 0 612.29 858.90] "
            b"/TrimBox [8.504 8.504 603.784 850.394] "
            b"/BleedBox [0 0 612.29 858.90] "
            b"/Resources << /XObject << /Im1 3 0 R >> /Font << /F1 4 0 R >> >> /Contents 2 0 R >>"
        )
        content = b"q 72 0 0 72 10 10 cm /Im1 Do Q 0 1 1 0 k"
        img_dict = b"<< /Type /XObject /Subtype /Image /Width 320 /Height 320 /ColorSpace /DeviceCMYK /BitsPerComponent 8 /Length 4 >>\nstream\n1234\nendstream"
        font_dict = b"<< /Type /Font /Subtype /TrueType /BaseFont /ABCDEF+PrintSans /FontDescriptor 5 0 R >>"
        fd_dict = b"<< /Type /FontDescriptor /FontName /ABCDEF+PrintSans /FontFile2 6 0 R >>"
        ff_dict = b"<< /Length 4 >>\nstream\nFONT\nendstream"
        objs = [page_dict, f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream", img_dict, font_dict, fd_dict, ff_dict]
    else:
        page_dict = (
            b"<< /Type /Page /MediaBox [0 0 595.28 841.89] "
            b"/Resources << /XObject << /Im1 3 0 R >> /Font << /F1 4 0 R >> >> /Contents 2 0 R >>"
        )
        content = b"q 144 0 0 144 10 10 cm /Im1 Do Q 1 0 0 rg"
        img_dict = b"<< /Type /XObject /Subtype /Image /Width 144 /Height 144 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Length 4 >>\nstream\n1234\nendstream"
        font_dict = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
        objs = [page_dict, f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream", img_dict, font_dict]

    out = bytearray(b"%PDF-1.4\n")
    for idx, body in enumerate(objs, start=1):
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")
    out.extend(b"%%EOF\n")
    dest.write_bytes(bytes(out))


def run_selftest() -> int:
    with tempfile.TemporaryDirectory(prefix="print-preflight-selftest-") as tmp:
        root = Path(tmp)
        bad_pdf = root / "bad.pdf"
        good_pdf = root / "good.pdf"
        _build_test_pdf(bad_pdf, good=False)
        _build_test_pdf(good_pdf, good=True)

        bad_rep = inspect_pdf(bad_pdf)
        bad_codes = {c["code"] for c in bad_rep["checks"]}
        for expected in ("NO_BLEED", "RGB_COLOR_DETECTED", "LOW_DPI_IMAGE", "UNEMBEDDED_FONT"):
            if expected not in bad_codes:
                print(f"Selftest failed: bad.pdf missed {expected}; got {bad_codes}", file=sys.stderr)
                return EXIT_ERROR
        if bad_rep["status"] != "FAIL":
            print(f"Selftest failed: expected bad.pdf FAIL, got {bad_rep['status']}", file=sys.stderr)
            return EXIT_ERROR

        good_rep = inspect_pdf(good_pdf)
        if good_rep["status"] != "PASS":
            print(f"Selftest failed: expected good.pdf PASS, got {good_rep}", file=sys.stderr)
            return EXIT_ERROR

        html_out = root / "report.html"
        html_out.write_text(render_html_report(good_rep), encoding="utf-8")
        if "PASS" not in html_out.read_text(encoding="utf-8"):
            print("Selftest failed: HTML report missing PASS badge.", file=sys.stderr)
            return EXIT_ERROR

        # Verify CLI exit codes: 4 on FAIL, 0 on PASS
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc_bad = main([str(bad_pdf), "--json"])
            rc_good = main([str(good_pdf), "--json"])
        if rc_bad != EXIT_PREFLIGHT_FAIL or rc_good != EXIT_OK:
            print(f"Selftest failed: expected exit codes (4, 0), got ({rc_bad}, {rc_good})", file=sys.stderr)
            return EXIT_ERROR

    print(
        "Selftest passed: bad PDF (RGB, 72 DPI, no bleed, unembedded font -> exit 4) "
        "and clean CMYK+bleed PDF (exit 0) verified."
    )
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Preflight a PDF before print: bleed, CMYK/RGB, spot inks, image DPI and font embedding."
    )
    parser.add_argument("pdf", nargs="?", help="Path to PDF file to inspect.")
    parser.add_argument("--min-dpi", type=float, default=300.0, help="Minimum image DPI threshold (default 300).")
    parser.add_argument("--min-bleed", type=float, default=3.0, help="Minimum bleed in mm (default 3.0).")
    parser.add_argument("--allow-rgb", action="store_true", help="Do not fail on RGB colours (e.g. digital-press workflows).")
    parser.add_argument("--html", metavar="FILE", help="Write a local HTML preflight report card.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite an existing --html report.")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON report.")
    parser.add_argument("--selftest", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()

    if not args.pdf:
        print("Error: provide a PDF file path.", file=sys.stderr)
        return EXIT_ERROR

    pdf_path = Path(args.pdf).expanduser()
    if not pdf_path.is_file():
        print(f"Error: PDF file not found: '{pdf_path}'.", file=sys.stderr)
        return EXIT_ERROR

    try:
        rep = inspect_pdf(
            pdf_path,
            min_dpi=args.min_dpi,
            min_bleed_mm=args.min_bleed,
            allow_rgb=args.allow_rgb,
        )
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if args.html:
        out_html = Path(args.html).expanduser()
        if out_html.exists() and not args.overwrite:
            print(f"Error: refusing to overwrite '{out_html}'. Re-run with --overwrite.", file=sys.stderr)
            return EXIT_ERROR
        try:
            out_html.parent.mkdir(parents=True, exist_ok=True)
            out_html.write_text(render_html_report(rep), encoding="utf-8")
            rep["html_report"] = str(out_html.resolve())
        except OSError as exc:
            print(f"Error: failed writing '{out_html}': {exc}", file=sys.stderr)
            return EXIT_ERROR

    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(f"Print Preflight ({rep['status']}): {pdf_path.name} (PDF {rep['pdf_version']}, {rep['page_count']} page(s))")
        print(f"  Colour spaces: {', '.join(rep['color_spaces']) or 'none detected'}")
        if rep["spot_inks"]:
            print(f"  Spot inks:     {', '.join(rep['spot_inks'])}")
        print(f"  Images:        {len(rep['images'])} | Fonts: {len(rep['fonts'])}")
        for c in rep["checks"]:
            print(f"  [{c['severity']}] {c['code']}: {c['message']}")
        if not rep["checks"]:
            print("  All checks clear.")
        if rep.get("html_report"):
            print(f"HTML report written: {rep['html_report']}")

    return EXIT_PREFLIGHT_FAIL if rep["status"] == "FAIL" else EXIT_OK


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(EXIT_ERROR)
