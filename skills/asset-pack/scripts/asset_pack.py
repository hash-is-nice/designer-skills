#!/usr/bin/env python3
"""Batch resize and centre-crop master artwork into exact favicon, social,
web and custom asset packs using macOS built-in 'sips' (zero pip installs).

Python 3.8+ standard library only. Strictly read-only on source artwork.
"""

from __future__ import annotations

import argparse
import datetime
import json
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

PRESETS: Dict[str, List[Dict[str, Any]]] = {
    "favicon": [
        {"name": "favicon-16.png", "width": 16, "height": 16, "mode": "cover", "format": "png"},
        {"name": "favicon-32.png", "width": 32, "height": 32, "mode": "cover", "format": "png"},
        {"name": "apple-touch-icon.png", "width": 180, "height": 180, "mode": "cover", "format": "png"},
        {"name": "icon-192.png", "width": 192, "height": 192, "mode": "cover", "format": "png"},
        {"name": "icon-512.png", "width": 512, "height": 512, "mode": "cover", "format": "png"},
    ],
    "social": [
        {"name": "og-1200x630.png", "width": 1200, "height": 630, "mode": "cover", "format": "png"},
        {"name": "twitter-1600x900.png", "width": 1600, "height": 900, "mode": "cover", "format": "png"},
        {"name": "instagram-square-1080x1080.png", "width": 1080, "height": 1080, "mode": "cover", "format": "png"},
        {"name": "instagram-portrait-1080x1350.png", "width": 1080, "height": 1350, "mode": "cover", "format": "png"},
        {"name": "vertical-1080x1920.png", "width": 1080, "height": 1920, "mode": "cover", "format": "png"},
    ],
    "web": [
        {"name": "hero-1920w.png", "width": 1920, "height": None, "mode": "fit-width", "format": "png"},
        {"name": "card-1200w.png", "width": 1200, "height": None, "mode": "fit-width", "format": "png"},
        {"name": "thumb-600w.png", "width": 600, "height": None, "mode": "fit-width", "format": "png"},
    ],
}

SIZE_RE = re.compile(r"^(\d+)x(\d+)$", re.I)


def _require_sips() -> str:
    sips = shutil.which("sips")
    if not sips:
        raise RuntimeError(
            "macOS 'sips' command not found. asset-pack currently requires macOS built-in sips."
        )
    return sips


def get_image_size(sips: str, path: Path) -> Tuple[int, int]:
    proc = subprocess.run(
        [sips, "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"sips failed reading '{path}': {proc.stderr.strip()}")
    wm = re.search(r"pixelWidth:\s*(\d+)", proc.stdout)
    hm = re.search(r"pixelHeight:\s*(\d+)", proc.stdout)
    if not wm or not hm:
        raise RuntimeError(f"Could not determine pixel dimensions of '{path}'.")
    return (int(wm.group(1)), int(hm.group(1)))


def render_variant(
    sips: str,
    src: Path,
    src_w: int,
    src_h: int,
    dest: Path,
    target_w: int,
    target_h: Optional[int],
    mode: str,
    fmt: str,
) -> Dict[str, Any]:
    """Produce a cover-cropped or width-fitted image without distorting aspect ratio."""
    upscaled = False
    with tempfile.TemporaryDirectory(prefix="asset-pack-work-") as work:
        tmp_work = Path(work) / f"stage.{fmt}"
        # Convert to target format first in temp workspace (never mutating src)
        p1 = subprocess.run(
            [sips, "-s", "format", fmt, str(src), "--out", str(tmp_work)],
            capture_output=True,
            text=True,
        )
        if p1.returncode != 0:
            raise RuntimeError(f"sips format conversion failed: {p1.stderr.strip()}")

        if mode == "fit-width" or target_h is None:
            final_w = target_w
            final_h = max(1, int(round(src_h * (target_w / float(src_w)))))
            if target_w > src_w:
                upscaled = True
            p2 = subprocess.run(
                [sips, "--resampleWidth", str(final_w), str(tmp_work), "--out", str(dest)],
                capture_output=True,
                text=True,
            )
            if p2.returncode != 0:
                raise RuntimeError(f"sips resize failed: {p2.stderr.strip()}")
        else:
            if target_w > src_w or target_h > src_h:
                upscaled = True
            # Centre-crop to exact target aspect ratio first, then resample
            target_ratio = target_w / float(target_h)
            src_ratio = src_w / float(src_h)
            if abs(src_ratio - target_ratio) > 1e-4:
                if src_ratio > target_ratio:
                    crop_h = src_h
                    crop_w = max(1, int(round(src_h * target_ratio)))
                else:
                    crop_w = src_w
                    crop_h = max(1, int(round(src_w / target_ratio)))
                pc = subprocess.run(
                    [sips, "--cropToHeightWidth", str(crop_h), str(crop_w), str(tmp_work)],
                    capture_output=True,
                    text=True,
                )
                if pc.returncode != 0:
                    raise RuntimeError(f"sips crop failed: {pc.stderr.strip()}")

            pr = subprocess.run(
                [sips, "--resampleHeightWidth", str(target_h), str(target_w), str(tmp_work), "--out", str(dest)],
                capture_output=True,
                text=True,
            )
            if pr.returncode != 0:
                raise RuntimeError(f"sips resample failed: {pr.stderr.strip()}")
            final_w, final_h = target_w, target_h

    actual_w, actual_h = get_image_size(sips, dest)
    return {
        "file": dest.name,
        "path": str(dest.resolve()),
        "width": actual_w,
        "height": actual_h,
        "size_bytes": dest.stat().st_size,
        "mode": mode,
        "upscaled": upscaled,
    }


def build_ico_from_pngs(png_paths: Sequence[Tuple[int, Path]], out_ico: Path) -> None:
    """Package one or more square PNGs into a standard multi-size .ico container."""
    images = [(size, p.read_bytes()) for size, p in png_paths]
    count = len(images)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + count * 16
    entries = bytearray()
    payload = bytearray()
    for size, data in images:
        dim_byte = 0 if size >= 256 else size
        entries.extend(struct.pack("<BBBBHHII", dim_byte, dim_byte, 0, 0, 1, 32, len(data), offset))
        payload.extend(data)
        offset += len(data)
    out_ico.write_bytes(bytes(header + entries + payload))


def _build_synthetic_png(path: Path, width: int = 512, height: int = 512) -> None:
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        row_px = bytes([20, 180, 100] if y < height // 2 else [15, 20, 18]) * width
        raw.extend(row_px)

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")
    path.write_bytes(png)


def run_selftest() -> int:
    try:
        sips = _require_sips()
    except RuntimeError as exc:
        print(f"Selftest failed: {exc}", file=sys.stderr)
        return EXIT_ERROR

    with tempfile.TemporaryDirectory(prefix="asset-pack-selftest-") as tmp:
        root = Path(tmp)
        src = root / "master.png"
        _build_synthetic_png(src, 512, 512)

        fav_out = root / "favicons"
        rc, manifest, err = run_pack(src, ["favicon"], [], fav_out, overwrite=False)
        if rc != EXIT_OK or err:
            print(f"Selftest failed: favicon pack error: {err}", file=sys.stderr)
            return EXIT_ERROR
        ico_path = fav_out / "favicon.ico"
        if not ico_path.is_file() or ico_path.read_bytes()[:4] != b"\x00\x00\x01\x00":
            print("Selftest failed: missing or invalid favicon.ico.", file=sys.stderr)
            return EXIT_ERROR
        if not (fav_out / "asset-pack-manifest.json").is_file():
            print("Selftest failed: missing asset-pack-manifest.json.", file=sys.stderr)
            return EXIT_ERROR

        # Overwrite guard check
        rc2, _, _ = run_pack(src, ["favicon"], [], fav_out, overwrite=False)
        if rc2 == EXIT_OK:
            print("Selftest failed: overwrite guard did not block re-run.", file=sys.stderr)
            return EXIT_ERROR

        # Social crop ratio verification
        soc_out = root / "social"
        rc_zero, _, err_zero = run_pack(src, [], ["0x0"], soc_out, overwrite=True)
        if rc_zero == EXIT_OK or not err_zero or "positive" not in err_zero.lower():
            print(f"Selftest failed: 0x0 size should fail cleanly, got rc={rc_zero} err={err_zero}", file=sys.stderr)
            return EXIT_ERROR

        rc3, sman, err3 = run_pack(src, [], ["300x150"], soc_out, overwrite=False)
        if rc3 != EXIT_OK or err3:
            print(f"Selftest failed: custom size failed: {err3}", file=sys.stderr)
            return EXIT_ERROR
        w, h = get_image_size(sips, soc_out / "asset-300x150.png")
        if (w, h) != (300, 150):
            print(f"Selftest failed: expected 300x150, got {w}x{h}", file=sys.stderr)
            return EXIT_ERROR

    print("Selftest passed: favicon pack + multi-size ICO, cover-crop resize, manifest & overwrite guard verified.")
    return EXIT_OK


def run_pack(
    src: Path,
    presets: Sequence[str],
    custom_sizes: Sequence[str],
    out_dir: Path,
    overwrite: bool,
) -> Tuple[int, Dict[str, Any], Optional[str]]:
    sips = _require_sips()
    if not src.is_file():
        return (EXIT_ERROR, {}, f"Source image not found: '{src}'.")

    specs: List[Dict[str, Any]] = []
    include_ico = False
    for pname in presets:
        key = pname.strip().lower()
        if key not in PRESETS:
            return (EXIT_ERROR, {}, f"Unknown preset '{pname}'. Available: {', '.join(sorted(PRESETS))}.")
        specs.extend(PRESETS[key])
        if key == "favicon":
            include_ico = True

    for sz in custom_sizes:
        m = SIZE_RE.match(sz.strip())
        if not m:
            return (EXIT_ERROR, {}, f"Invalid custom size '{sz}'. Expected WIDTHxHEIGHT (e.g. 1200x630).")
        w, h = int(m.group(1)), int(m.group(2))
        if w <= 0 or h <= 0:
            return (EXIT_ERROR, {}, f"Invalid custom size '{sz}'. Width and height must both be positive integers.")
        specs.append({"name": f"asset-{w}x{h}.png", "width": w, "height": h, "mode": "cover", "format": "png"})

    if not specs:
        return (EXIT_ERROR, {}, "No presets or custom sizes selected.")

    planned_files = [out_dir / s["name"] for s in specs]
    if include_ico:
        planned_files.append(out_dir / "favicon.ico")

    if not overwrite:
        existing = [p for p in planned_files if p.exists()]
        if existing:
            return (
                EXIT_ERROR,
                {},
                f"Refusing to overwrite existing file '{existing[0]}'. Re-run with --overwrite to replace.",
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    src_w, src_h = get_image_size(sips, src)
    outputs: List[Dict[str, Any]] = []
    for sp in specs:
        dest = out_dir / sp["name"]
        outputs.append(
            render_variant(
                sips,
                src,
                src_w,
                src_h,
                dest,
                sp["width"],
                sp["height"],
                sp["mode"],
                sp["format"],
            )
        )

    if include_ico:
        ico_dest = out_dir / "favicon.ico"
        build_ico_from_pngs([(16, out_dir / "favicon-16.png"), (32, out_dir / "favicon-32.png")], ico_dest)
        outputs.append(
            {
                "file": "favicon.ico",
                "path": str(ico_dest.resolve()),
                "width": 32,
                "height": 32,
                "size_bytes": ico_dest.stat().st_size,
                "mode": "ico-bundle(16,32)",
                "upscaled": False,
            }
        )

    manifest = {
        "schema_version": 1,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": {"path": str(src.resolve()), "width": src_w, "height": src_h},
        "out_dir": str(out_dir.resolve()),
        "count": len(outputs),
        "outputs": outputs,
    }
    (out_dir / "asset-pack-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return (EXIT_OK, manifest, None)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Batch resize and centre-crop master artwork into favicon, social, web or custom asset packs."
    )
    parser.add_argument("input", nargs="?", help="Path to master image (PNG, JPEG, TIFF, PSD, etc.).")
    parser.add_argument("--preset", action="append", default=[], help="Preset pack: favicon, social, web (repeatable).")
    parser.add_argument("--size", action="append", default=[], help="Custom WIDTHxHEIGHT cover crop (repeatable).")
    parser.add_argument("--out", metavar="DIR", help="Destination directory for exported assets.")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing output files.")
    parser.add_argument("--list-presets", action="store_true", help="List available presets and dimensions.")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output.")
    parser.add_argument("--selftest", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()

    if args.list_presets:
        if args.json:
            print(json.dumps(PRESETS, indent=2))
        else:
            for pname, items in PRESETS.items():
                print(f"{pname}:")
                for it in items:
                    dims = f"{it['width']}x{it['height']}" if it["height"] else f"{it['width']}w"
                    print(f"  - {it['name']} ({dims}, {it['mode']})")
                if pname == "favicon":
                    print("  - favicon.ico (16x16 + 32x32 bundle)")
        return EXIT_OK

    if not args.input or not args.out:
        print("Error: supply an input image and --out <dir> (plus --preset or --size).", file=sys.stderr)
        return EXIT_ERROR

    try:
        rc, manifest, err = run_pack(
            Path(args.input).expanduser(),
            args.preset,
            args.size,
            Path(args.out).expanduser(),
            args.overwrite,
        )
    except (RuntimeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if rc != EXIT_OK:
        print(f"Error: {err}", file=sys.stderr)
        return rc

    if args.json:
        print(json.dumps(manifest, indent=2))
        return EXIT_OK

    print(f"Exported {manifest['count']} asset(s) to {manifest['out_dir']}:")
    for o in manifest["outputs"]:
        warn = " [upscaled]" if o["upscaled"] else ""
        print(f"  - {o['file']} ({o['width']}x{o['height']}, {o['size_bytes']} B){warn}")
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
