#!/usr/bin/env python3
"""Turn a brand colour palette (hex list, JSON or image) into WCAG 2.1 contrast
pairs, CSS custom properties, Tailwind tokens, an Adobe Swatch Exchange (.ase)
file, and a local HTML preview.

Python 3.8+ standard library only (uses macOS sips for non-PNG image inputs).
"""

from __future__ import annotations

import argparse
import collections
import datetime
import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

EXIT_OK = 0
EXIT_ERROR = 1

HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
SLUG_RE = re.compile(r"[^a-z0-9]+")


def parse_hex(raw: str) -> Tuple[str, Tuple[int, int, int]]:
    m = HEX_RE.match(raw.strip())
    if not m:
        raise ValueError(f"Invalid hex colour: '{raw}' (expected #rgb, #rrggbb or #rrggbbaa).")
    h = m.group(1)
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    elif len(h) == 8:
        h = h[:6]
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return (f"#{h.lower()}", (r, g, b))


def slugify(name: str) -> str:
    s = SLUG_RE.sub("-", name.strip().lower()).strip("-")
    return s or "color"


def relative_luminance(rgb: Tuple[int, int, int]) -> float:
    def lin(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(rgb_a: Tuple[int, int, int], rgb_b: Tuple[int, int, int]) -> float:
    la = relative_luminance(rgb_a)
    lb = relative_luminance(rgb_b)
    hi, lo = max(la, lb), min(la, lb)
    return round((hi + 0.05) / (lo + 0.05), 2)


def wcag_grade(ratio: float) -> str:
    if ratio >= 7.0:
        return "AAA"
    if ratio >= 4.5:
        return "AA"
    if ratio >= 3.0:
        return "AA-Large"
    return "FAIL"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def extract_palette_from_png(png_path: Path, count: int = 6) -> List[Tuple[str, str]]:
    """Extract dominant colours from an 8-bit RGB/RGBA/Palette PNG using stdlib zlib."""
    data = png_path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"'{png_path}' is not a PNG file.")

    pos = 8
    width = height = bit_depth = color_type = 0
    idat = bytearray()
    plte: List[Tuple[int, int, int]] = []

    while pos + 8 <= len(data):
        length, ctype = struct.unpack_from(">I4s", data, pos)
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(chunk) >= 13:
            width, height, bit_depth, color_type, _comp, _flt, interlace = struct.unpack_from(
                ">IIBBBBB", chunk, 0
            )
            if interlace != 0:
                raise ValueError("Interlaced PNGs are not supported by the stdlib extractor.")
            if bit_depth != 8:
                raise ValueError(f"Only 8-bit PNGs are supported (got {bit_depth}-bit).")
        elif ctype == b"PLTE":
            for i in range(0, len(chunk) - 2, 3):
                plte.append((chunk[i], chunk[i + 1], chunk[i + 2]))
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break

    bpp_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    bpp = bpp_map.get(color_type)
    if bpp is None or width == 0 or height == 0:
        raise ValueError("Unsupported PNG colour type or empty dimensions.")

    raw = zlib.decompress(bytes(idat))
    stride = width * bpp
    recon = bytearray(height * stride)
    in_pos = 0
    for y in range(height):
        flt = raw[in_pos]
        in_pos += 1
        row_start = y * stride
        prev_start = (y - 1) * stride
        for x in range(stride):
            val = raw[in_pos]
            in_pos += 1
            a = recon[row_start + x - bpp] if x >= bpp else 0
            b = recon[prev_start + x] if y > 0 else 0
            c = recon[prev_start + x - bpp] if (x >= bpp and y > 0) else 0
            if flt == 0:
                recon[row_start + x] = val
            elif flt == 1:
                recon[row_start + x] = (val + a) & 0xFF
            elif flt == 2:
                recon[row_start + x] = (val + b) & 0xFF
            elif flt == 3:
                recon[row_start + x] = (val + ((a + b) >> 1)) & 0xFF
            elif flt == 4:
                recon[row_start + x] = (val + _paeth(a, b, c)) & 0xFF
            else:
                raise ValueError(f"Unsupported PNG filter type {flt}.")

    # Quantise into 16-step buckets, sampling cleanly for speed on large images
    step_y = max(1, height // 120)
    step_x = max(1, width // 120)
    buckets: Dict[Tuple[int, int, int], List[int]] = {}
    for y in range(0, height, step_y):
        row = y * stride
        for x in range(0, width, step_x):
            off = row + x * bpp
            if color_type == 2:
                r, g, b = recon[off], recon[off + 1], recon[off + 2]
            elif color_type == 6:
                if recon[off + 3] < 128:
                    continue
                r, g, b = recon[off], recon[off + 1], recon[off + 2]
            elif color_type == 3:
                idx = recon[off]
                if idx >= len(plte):
                    continue
                r, g, b = plte[idx]
            elif color_type in (0, 4):
                if color_type == 4 and recon[off + 1] < 128:
                    continue
                r = g = b = recon[off]
            else:
                continue
            key = (r >> 4, g >> 4, b >> 4)
            acc = buckets.get(key)
            if acc is None:
                buckets[key] = [1, r, g, b]
            else:
                acc[0] += 1
                acc[1] += r
                acc[2] += g
                acc[3] += b

    ranked = sorted(buckets.values(), key=lambda v: v[0], reverse=True)
    chosen: List[Tuple[int, int, int]] = []
    for cnt, rs, gs, bs in ranked:
        rgb = (rs // cnt, gs // cnt, bs // cnt)
        if all(
            (rgb[0] - o[0]) ** 2 + (rgb[1] - o[1]) ** 2 + (rgb[2] - o[2]) ** 2 > 1400
            for o in chosen
        ):
            chosen.append(rgb)
        if len(chosen) >= count:
            break

    return [(f"color-{i + 1}", f"#{r:02x}{g:02x}{b:02x}") for i, (r, g, b) in enumerate(chosen)]


def extract_palette_from_image(img_path: Path, count: int = 6) -> List[Tuple[str, str]]:
    if not img_path.is_file():
        raise FileNotFoundError(f"Image not found: '{img_path}'")
    if img_path.suffix.lower() == ".png":
        try:
            return extract_palette_from_png(img_path, count=count)
        except ValueError as png_err:
            # Fall back to macOS sips for 16-bit or interlaced PNGs
            if not shutil.which("sips"):
                raise png_err
    sips = shutil.which("sips")
    if not sips:
        raise ValueError(
            "Non-PNG image extraction requires macOS 'sips'. Convert the image to 8-bit non-interlaced PNG first or supply hex codes."
        )
    with tempfile.TemporaryDirectory(prefix="brand-tokens-img-") as tmp:
        tmp_png = Path(tmp) / "converted.png"
        proc = subprocess.run(
            [sips, "-s", "format", "png", "-Z", "256", str(img_path), "--out", str(tmp_png)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not tmp_png.is_file():
            raise ValueError(f"sips failed to convert '{img_path}': {proc.stderr.strip()}")
        return extract_palette_from_png(tmp_png, count=count)


def build_ase_bytes(swatches: Sequence[Dict[str, Any]], group_name: str = "Brand Palette") -> bytes:
    """Build a valid Adobe Swatch Exchange (ASE v1.0) binary file."""
    blocks = bytearray()

    def write_group_start(title: str) -> bytes:
        utf16 = (title + "\x00").encode("utf-16-be")
        payload = struct.pack(">H", len(title) + 1) + utf16
        return struct.pack(">HI", 0xC001, len(payload)) + payload

    def write_color_block(name: str, rgb: Sequence[int]) -> bytes:
        utf16 = (name + "\x00").encode("utf-16-be")
        rf, gf, bf = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
        # Color type: 0 = Global, 1 = Spot, 2 = Normal/Process
        payload = (
            struct.pack(">H", len(name) + 1)
            + utf16
            + b"RGB "
            + struct.pack(">fffH", rf, gf, bf, 0)
        )
        return struct.pack(">HI", 0x0001, len(payload)) + payload

    def write_group_end() -> bytes:
        return struct.pack(">HI", 0xC002, 0)

    blocks.extend(write_group_start(group_name))
    for sw in swatches:
        blocks.extend(write_color_block(sw["name"], sw["rgb"]))
    blocks.extend(write_group_end())

    num_blocks = len(swatches) + 2
    header = struct.pack(">4sHHI", b"ASEF", 1, 0, num_blocks)
    return bytes(header + blocks)


def analyse_palette(raw_items: Sequence[Tuple[str, str]]) -> Dict[str, Any]:
    swatches: List[Dict[str, Any]] = []
    seen_slugs: Set[str] = set()
    for idx, (raw_name, raw_hex) in enumerate(raw_items):
        hex_norm, rgb = parse_hex(raw_hex)
        base_slug = slugify(raw_name) if raw_name else f"color-{idx + 1}"
        slug = base_slug
        n = 2
        while slug in seen_slugs:
            slug = f"{base_slug}-{n}"
            n += 1
        seen_slugs.add(slug)

        on_white = contrast_ratio(rgb, (255, 255, 255))
        on_black = contrast_ratio(rgb, (0, 0, 0))
        swatches.append(
            {
                "name": raw_name or slug,
                "slug": slug,
                "hex": hex_norm,
                "rgb": list(rgb),
                "luminance": round(relative_luminance(rgb), 4),
                "contrast_on_white": on_white,
                "contrast_on_black": on_black,
                "best_text": "#ffffff" if on_white >= on_black else "#000000",
            }
        )

    pairs: List[Dict[str, Any]] = []
    for i, a in enumerate(swatches):
        for j, b in enumerate(swatches):
            if i >= j:
                continue
            ratio = contrast_ratio(tuple(a["rgb"]), tuple(b["rgb"]))
            pairs.append(
                {
                    "a": a["slug"],
                    "b": b["slug"],
                    "a_hex": a["hex"],
                    "b_hex": b["hex"],
                    "ratio": ratio,
                    "grade": wcag_grade(ratio),
                    "aa_normal": ratio >= 4.5,
                    "aa_large": ratio >= 3.0,
                    "aaa_normal": ratio >= 7.0,
                }
            )
    pairs.sort(key=lambda p: p["ratio"], reverse=True)
    return {"swatches": swatches, "pairs": pairs}


def render_css(swatches: Sequence[Dict[str, Any]], prefix: str = "brand") -> str:
    clean_prefix = slugify(prefix)
    lines = ["/* Generated by brand-tokens */", ":root {"]
    for sw in swatches:
        lines.append(f"  --{clean_prefix}-{sw['slug']}: {sw['hex']};")
    lines.append("}")
    return "\n".join(lines) + "\n"


def render_tailwind_json(swatches: Sequence[Dict[str, Any]]) -> str:
    return json.dumps({sw["slug"]: sw["hex"] for sw in swatches}, indent=2) + "\n"


def render_preview_html(report: Dict[str, Any], title: str) -> str:
    swatches = report["swatches"]
    pairs = report["pairs"]
    cards = []
    for sw in swatches:
        cards.append(
            f"""<div class="swatch">
        <div class="chip" style="background:{sw['hex']};color:{sw['best_text']}">
          <span>{html.escape(sw['hex'])}</span>
        </div>
        <div class="swatch-meta">
          <strong>{html.escape(sw['name'])}</strong>
          <code>--brand-{html.escape(sw['slug'])}</code>
          <small>RGB({sw['rgb'][0]}, {sw['rgb'][1]}, {sw['rgb'][2]}) · W {sw['contrast_on_white']}:1 · B {sw['contrast_on_black']}:1</small>
        </div>
      </div>"""
        )

    rows = []
    for p in pairs:
        badge_cls = "pass" if p["aa_normal"] else ("warn" if p["aa_large"] else "fail")
        rows.append(
            f"""<tr>
        <td><span class="dot" style="background:{p['a_hex']}"></span>{html.escape(p['a'])}</td>
        <td><span class="dot" style="background:{p['b_hex']}"></span>{html.escape(p['b'])}</td>
        <td><span class="sample-pill" style="background:{p['a_hex']};color:{p['b_hex']}">Aa Sample</span></td>
        <td><strong>{p['ratio']}:1</strong></td>
        <td><span class="grade {badge_cls}">{p['grade']}</span></td>
      </tr>"""
        )

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
  :root {{ --bg:#0b0d0c; --surface:#121614; --border:#222a25; --text:#edf2ee; --muted:#8a998f; --accent:#3ddc84; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:32px; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
  main {{ max-width:1080px; margin:0 auto; display:grid; gap:28px; }}
  h1,h2 {{ margin:0 0 12px; font-weight:600; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(210px,1fr)); gap:16px; }}
  .swatch {{ background:var(--surface); border:1px solid var(--border); border-radius:10px; overflow:hidden; }}
  .chip {{ height:104px; display:flex; align-items:flex-end; padding:12px; font-family:ui-monospace,monospace; font-size:13px; }}
  .swatch-meta {{ padding:12px; display:grid; gap:4px; }}
  .swatch-meta code {{ color:var(--accent); font-size:12px; }}
  .swatch-meta small {{ color:var(--muted); font-size:11px; }}
  table {{ width:100%; border-collapse:collapse; background:var(--surface); border:1px solid var(--border); border-radius:10px; overflow:hidden; }}
  th,td {{ padding:10px 14px; border-bottom:1px solid var(--border); text-align:left; font-size:13px; }}
  th {{ color:var(--muted); font-weight:500; }}
  .dot {{ display:inline-block; width:12px; height:12px; border-radius:50%; margin-right:8px; vertical-align:middle; border:1px solid rgba(255,255,255,0.2); }}
  .sample-pill {{ padding:4px 10px; border-radius:5px; font-weight:600; font-size:12px; }}
  .grade {{ font-family:ui-monospace,monospace; font-size:11px; padding:3px 8px; border-radius:4px; }}
  .grade.pass {{ background:#123822; color:#4ee890; }}
  .grade.warn {{ background:#3b2f10; color:#f2c94c; }}
  .grade.fail {{ background:#3d1619; color:#ff7b82; }}
  footer {{ font-size:12px; color:var(--muted); }}
</style>
</head>
<body>
<main>
  <header>
    <h1>{html.escape(title)}</h1>
    <div style="color:var(--muted);font-size:13px">{len(swatches)} swatches · {len(pairs)} WCAG 2.1 contrast pairs</div>
  </header>
  <section class="grid">{"".join(cards)}</section>
  <section>
    <h2>WCAG 2.1 Contrast Matrix</h2>
    <table>
      <thead><tr><th>Colour A</th><th>Colour B</th><th>Sample</th><th>Ratio</th><th>Grade</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
  </section>
  <footer>Generated locally by brand-tokens on {ts}.</footer>
</main>
</body>
</html>
"""


def _build_synthetic_png(path: Path) -> None:
    """Write a tiny valid 8x8 RGB PNG with two flat colour bands for selftest."""
    width, height = 8, 8
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter None
        rgb = (11, 13, 12) if y < 4 else (61, 220, 132)
        for _ in range(width):
            raw.extend(rgb)

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")
    path.write_bytes(png)


def run_selftest() -> int:
    # 1. Exact WCAG black/white check
    bw = contrast_ratio((0, 0, 0), (255, 255, 255))
    if bw != 21.0:
        print(f"Selftest failed: expected black/white 21.0, got {bw}", file=sys.stderr)
        return EXIT_ERROR

    with tempfile.TemporaryDirectory(prefix="brand-tokens-selftest-") as tmp:
        root = Path(tmp)
        png_path = root / "sample.png"
        _build_synthetic_png(png_path)
        extracted = extract_palette_from_png(png_path, count=2)
        if len(extracted) != 2:
            print(f"Selftest failed: PNG extraction expected 2 colours, got {extracted}", file=sys.stderr)
            return EXIT_ERROR

        report = analyse_palette([("ink", "#0b0d0c"), ("paper", "#f5f6f4"), ("signal", "#3ddc84")])
        ase = build_ase_bytes(report["swatches"], "Selftest")
        if ase[:4] != b"ASEF":
            print("Selftest failed: invalid ASE magic header.", file=sys.stderr)
            return EXIT_ERROR

        out_dir = root / "out"
        rc, err = write_outputs(report, out_dir, "Selftest Palette", "brand", overwrite=False)
        if rc != EXIT_OK or err:
            print(f"Selftest failed: output write failed: {err}", file=sys.stderr)
            return EXIT_ERROR
        for fname in ("tokens.css", "tailwind-colors.json", "palette.ase", "tokens.json", "palette-preview.html"):
            if not (out_dir / fname).is_file():
                print(f"Selftest failed: missing output file {fname}", file=sys.stderr)
                return EXIT_ERROR

        rc2, _ = write_outputs(report, out_dir, "Selftest Palette", "brand", overwrite=False)
        if rc2 == EXIT_OK:
            print("Selftest failed: overwrite guard failed.", file=sys.stderr)
            return EXIT_ERROR

        # Verify nested Tailwind-style JSON, 8-digit hex, and --prefix sanitisation
        nested_json = root / "tailwind.json"
        nested_json.write_text(json.dumps({"brand": {"500": "#3ddc84ff", "900": "#0b0d0c"}}), encoding="utf-8")
        nested_items = parse_palette_file(nested_json)
        if len(nested_items) != 2 or nested_items[0][0] != "brand-500":
            print(f"Selftest failed: nested palette parsing failed: {nested_items}", file=sys.stderr)
            return EXIT_ERROR
        css_san = render_css(report["swatches"], prefix="a;b")
        if "--a-b-ink:" not in css_san or ";" in css_san.split(":", 1)[0]:
            print(f"Selftest failed: --prefix sanitisation failed: {css_san}", file=sys.stderr)
            return EXIT_ERROR

    print("Selftest passed: WCAG math, PNG extraction, nested JSON, prefix sanitisation, ASE binary & overwrite guard verified.")
    return EXIT_OK


def write_outputs(
    report: Dict[str, Any],
    out_dir: Path,
    title: str,
    prefix: str,
    overwrite: bool,
) -> Tuple[int, Optional[str]]:
    targets = [
        out_dir / "tokens.css",
        out_dir / "tailwind-colors.json",
        out_dir / "palette.ase",
        out_dir / "tokens.json",
        out_dir / "palette-preview.html",
    ]
    if not overwrite:
        existing = [p for p in targets if p.exists()]
        if existing:
            return (
                EXIT_ERROR,
                f"Refusing to overwrite existing file '{existing[0]}'. Re-run with --overwrite to replace.",
            )

    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "tokens.css").write_text(render_css(report["swatches"], prefix), encoding="utf-8")
        (out_dir / "tailwind-colors.json").write_text(render_tailwind_json(report["swatches"]), encoding="utf-8")
        (out_dir / "palette.ase").write_bytes(build_ase_bytes(report["swatches"], title))
        (out_dir / "tokens.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        (out_dir / "palette-preview.html").write_text(render_preview_html(report, title), encoding="utf-8")
    except OSError as exc:
        return (EXIT_ERROR, f"Failed writing outputs to '{out_dir}': {exc}")
    return (EXIT_OK, None)


def parse_color_specs(specs: Sequence[str]) -> List[Tuple[str, str]]:
    items: List[Tuple[str, str]] = []
    for raw_spec in specs:
        for token in raw_spec.split(","):
            token = token.strip()
            if not token:
                continue
            if "=" in token:
                name, hx = token.split("=", 1)
                items.append((name.strip(), hx.strip()))
            else:
                items.append((f"color-{len(items) + 1}", token))
    return items


def _flatten_palette_dict(obj: Dict[str, Any], parent_key: str = "") -> List[Tuple[str, str]]:
    items: List[Tuple[str, str]] = []
    for k, v in obj.items():
        name = f"{parent_key}-{k}" if parent_key else str(k)
        if isinstance(v, str):
            items.append((name, v))
        elif isinstance(v, dict):
            items.extend(_flatten_palette_dict(v, name))
    return items


def parse_palette_file(path: Path) -> List[Tuple[str, str]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items: List[Tuple[str, str]] = []
    if isinstance(raw, dict):
        items = _flatten_palette_dict(raw)
    elif isinstance(raw, list):
        for i, entry in enumerate(raw):
            if isinstance(entry, str):
                items.append((f"color-{i + 1}", entry))
            elif isinstance(entry, dict) and entry.get("hex"):
                items.append((str(entry.get("name") or f"color-{i + 1}"), str(entry["hex"])))
    if not items:
        raise ValueError(f"No colours found in '{path}'. Expected flat/nested name->hex dict or list of hex/objects.")
    return items


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate WCAG contrast pairs, CSS variables, Tailwind JSON, Adobe .ase swatches and HTML preview."
    )
    parser.add_argument(
        "--colors",
        action="append",
        help="Comma-separated hex colours or name=#hex pairs (repeatable).",
    )
    parser.add_argument("--palette", metavar="JSON", help="JSON file mapping colour names to hex codes.")
    parser.add_argument("--from-image", metavar="IMG", help="Extract dominant palette from a PNG (or JPEG/WebP via macOS sips).")
    parser.add_argument("--count", type=int, default=6, help="Number of colours to extract with --from-image (default 6).")
    parser.add_argument("--out", metavar="DIR", help="Output directory for CSS, Tailwind, ASE, JSON and HTML preview.")
    parser.add_argument("--title", default="Brand Palette", help="Palette title used in ASE group and HTML preview.")
    parser.add_argument("--prefix", default="brand", help="CSS custom property prefix (default: brand).")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing output files.")
    parser.add_argument("--json", action="store_true", help="Emit JSON report to stdout.")
    parser.add_argument("--selftest", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()

    if args.count < 1:
        print("Error: --count must be at least 1.", file=sys.stderr)
        return EXIT_ERROR

    raw_items: List[Tuple[str, str]] = []
    try:
        if args.colors:
            raw_items.extend(parse_color_specs(args.colors))
        if args.palette:
            raw_items.extend(parse_palette_file(Path(args.palette).expanduser()))
        if args.from_image:
            raw_items.extend(extract_palette_from_image(Path(args.from_image).expanduser(), count=args.count))
        if not raw_items:
            print("Error: supply --colors, --palette or --from-image.", file=sys.stderr)
            return EXIT_ERROR
        report = analyse_palette(raw_items)
    except (ValueError, FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    out_written: Optional[str] = None
    if args.out:
        out_dir = Path(args.out).expanduser()
        rc, err = write_outputs(report, out_dir, args.title, args.prefix, args.overwrite)
        if rc != EXIT_OK:
            print(f"Error: {err}", file=sys.stderr)
            return rc
        out_written = str(out_dir.resolve())

    if args.json:
        payload = dict(report)
        payload["out_dir"] = out_written
        print(json.dumps(payload, indent=2))
        return EXIT_OK

    print(f"Swatches ({len(report['swatches'])}):")
    for sw in report["swatches"]:
        print(f"  - {sw['name']} ({sw['hex']}): on-white {sw['contrast_on_white']}:1, on-black {sw['contrast_on_black']}:1")
    print(f"Accessible pairs (AA normal >= 4.5:1): {sum(1 for p in report['pairs'] if p['aa_normal'])}/{len(report['pairs'])}")
    if out_written:
        print(f"Outputs written to {out_written} (tokens.css, tailwind-colors.json, palette.ase, tokens.json, palette-preview.html)")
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
