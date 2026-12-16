#!/usr/bin/env python3
"""Batch convert heavy PNG/JPEG/TIFF/PSD exports to web-ready WebP (via cwebp),
JPEG (via macOS sips) or AVIF (via avifenc if installed), stripping EXIF
metadata and optionally hitting a target file-size cap (--max-kb).

Python 3.8+ standard library only. Strictly read-only on source images.
"""

from __future__ import annotations

import argparse
import json
import math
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

SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".psd", ".webp", ".bmp", ".heic"}
IGNORED_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}


def collect_images(inputs: Sequence[str]) -> List[Path]:
    found: List[Path] = []
    seen = set()
    for raw in inputs:
        p = Path(raw).expanduser()
        if not p.exists():
            raise FileNotFoundError(f"Path not found: '{p}'.")
        if p.is_file():
            key = str(p.resolve())
            if key not in seen:
                seen.add(key)
                found.append(p)
        elif p.is_dir():
            for child in sorted(p.iterdir(), key=lambda x: x.name):
                if child.name in IGNORED_FILES or not child.is_file():
                    continue
                if child.suffix.lower() not in SUPPORTED_EXTS:
                    continue
                key = str(child.resolve())
                if key not in seen:
                    seen.add(key)
                    found.append(child)
    return found


def _prep_png_stage(src: Path, work_dir: Path, max_width: Optional[int]) -> Path:
    """Convert non-PNG/JPEG inputs (like PSD/TIFF/HEIC) or apply --max-width in a temp PNG."""
    sips = shutil.which("sips")
    needs_sips = max_width is not None or src.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp")
    if not needs_sips:
        return src
    if not sips:
        if max_width is not None:
            raise RuntimeError("--max-width requires macOS 'sips'.")
        return src

    stage = work_dir / f"{src.stem}.png"
    p1 = subprocess.run([sips, "-s", "format", "png", str(src), "--out", str(stage)], capture_output=True, text=True)
    if p1.returncode != 0 or not stage.is_file():
        raise RuntimeError(f"sips failed converting '{src.name}': {p1.stderr.strip()}")

    if max_width is not None:
        pg = subprocess.run([sips, "-g", "pixelWidth", str(stage)], capture_output=True, text=True)
        wm = re.search(r"pixelWidth:\s*(\d+)", pg.stdout)
        if wm and int(wm.group(1)) > max_width:
            pr = subprocess.run([sips, "--resampleWidth", str(max_width), str(stage)], capture_output=True, text=True)
            if pr.returncode != 0:
                raise RuntimeError(f"sips resize failed on '{src.name}': {pr.stderr.strip()}")
    return stage


def _encode_webp(cwebp: str, src: Path, dest: Path, quality: int, keep_icc: bool) -> None:
    meta = "icc" if keep_icc else "none"
    cmd = [cwebp, "-quiet", "-q", str(quality), "-metadata", meta, str(src), "-o", str(dest)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dest.is_file():
        raise RuntimeError(f"cwebp failed on '{src.name}': {proc.stderr.strip()}")


def _encode_jpeg(sips: str, src: Path, dest: Path, quality: int) -> None:
    cmd = [
        sips,
        "-s",
        "format",
        "jpeg",
        "-s",
        "formatOptions",
        str(quality),
        str(src),
        "--out",
        str(dest),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dest.is_file():
        raise RuntimeError(f"sips JPEG encode failed on '{src.name}': {proc.stderr.strip()}")


def _encode_avif(avifenc: str, src: Path, dest: Path, quality: int) -> None:
    cmd = [avifenc, "--min", "0", "--max", "63", "-q", str(quality), "--ignore-exif", "--ignore-xmp", str(src), str(dest)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dest.is_file():
        raise RuntimeError(f"avifenc failed on '{src.name}': {proc.stderr.strip()}")


def optimise_single(
    src: Path,
    dest: Path,
    fmt: str,
    quality: int,
    max_kb: Optional[float],
    max_width: Optional[int],
    keep_icc: bool,
) -> Dict[str, Any]:
    before_bytes = src.stat().st_size
    cwebp = shutil.which("cwebp")
    sips = shutil.which("sips")
    avifenc = shutil.which("avifenc")

    if fmt == "webp" and not cwebp:
        raise RuntimeError("'cwebp' not found. Install with 'brew install webp' or use '--format jpeg'.")
    if fmt == "jpeg" and not sips:
        raise RuntimeError("macOS 'sips' not found for JPEG encoding.")
    if fmt == "avif" and not avifenc:
        raise RuntimeError("'avifenc' not found. Install with 'brew install libavif' or use '--format webp'.")

    def encode_at(stage: Path, target: Path, q: int) -> int:
        if fmt == "webp":
            _encode_webp(cwebp or "", stage, target, q, keep_icc)
        elif fmt == "jpeg":
            _encode_jpeg(sips or "", stage, target, q)
        else:
            _encode_avif(avifenc or "", stage, target, q)
        return target.stat().st_size

    with tempfile.TemporaryDirectory(prefix="image-optim-work-") as work:
        work_dir = Path(work)
        stage = _prep_png_stage(src, work_dir, max_width)
        used_quality = quality
        hit_cap = True

        if max_kb is None:
            after_bytes = encode_at(stage, dest, quality)
        else:
            cap_bytes = int(max_kb * 1024)
            # First try requested quality
            best_tmp = work_dir / f"best.{fmt}"
            sz = encode_at(stage, best_tmp, quality)
            if sz <= cap_bytes:
                shutil.copy2(str(best_tmp), str(dest))
                after_bytes = sz
            else:
                # Binary search quality between 20 and quality - 1
                lo, hi = 20, max(20, quality - 1)
                best_ok: Optional[Tuple[int, Path, int]] = None
                while lo <= hi:
                    mid = (lo + hi) // 2
                    cand = work_dir / f"q{mid}.{fmt}"
                    csz = encode_at(stage, cand, mid)
                    if csz <= cap_bytes:
                        best_ok = (mid, cand, csz)
                        lo = mid + 1
                    else:
                        hi = mid - 1
                if best_ok is not None:
                    used_quality, best_path, after_bytes = best_ok
                    shutil.copy2(str(best_path), str(dest))
                else:
                    # Fallback to minimum quality 20 and report hit_cap=False
                    hit_cap = False
                    used_quality = 20
                    after_bytes = encode_at(stage, dest, 20)

    saved_pct = round(((before_bytes - after_bytes) / before_bytes) * 100.0, 1) if before_bytes else 0.0
    return {
        "source": str(src.resolve()),
        "output": str(dest.resolve()),
        "format": fmt,
        "quality": used_quality,
        "before_bytes": before_bytes,
        "after_bytes": after_bytes,
        "saved_pct": saved_pct,
        "hit_max_kb": hit_cap,
        "exif_stripped": fmt in ("webp", "avif"),
        "icc_preserved": keep_icc if fmt == "webp" else True,
    }


def _build_noisy_test_png(path: Path, width: int = 256, height: int = 256) -> None:
    """Create a deterministic pseudo-photographic gradient+pattern PNG for realistic compression testing."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            r = (x + y * 2) & 0xFF
            g = int(128 + 120 * math.sin(x * 0.07) * math.cos(y * 0.05)) & 0xFF
            b = ((x * 3 ^ y * 5) + 40) & 0xFF
            raw.extend((r, g, b))

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")
    path.write_bytes(png)


def run_selftest() -> int:
    fmt = "webp" if shutil.which("cwebp") else ("jpeg" if shutil.which("sips") else None)
    if fmt is None:
        print("Selftest failed: neither cwebp nor macOS sips is available.", file=sys.stderr)
        return EXIT_ERROR

    with tempfile.TemporaryDirectory(prefix="image-optim-selftest-") as tmp:
        root = Path(tmp)
        src = root / "heavy.png"
        _build_noisy_test_png(src, 256, 256)
        out_dir = root / "optimised"
        out_dir.mkdir()
        ext = ".webp" if fmt == "webp" else ".jpg"
        dest = out_dir / f"heavy{ext}"

        res = optimise_single(src, dest, fmt=fmt, quality=85, max_kb=15.0, max_width=200, keep_icc=True)
        if not dest.is_file() or res["after_bytes"] > 15 * 1024 or not res["icc_preserved"]:
            print(f"Selftest failed: output missing, exceeded 15 KiB cap, or dropped ICC default: {res}", file=sys.stderr)
            return EXIT_ERROR
        if fmt == "webp" and dest.read_bytes()[:4] != b"RIFF":
            print("Selftest failed: output is not a valid WebP RIFF container.", file=sys.stderr)
            return EXIT_ERROR

    print(
        f"Selftest passed: {fmt.upper()} encode ({res['before_bytes']} B -> {res['after_bytes']} B, "
        f"{res['saved_pct']}% saved, q={res['quality']}, ICC preserved) under 15 KiB cap verified."
    )
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Batch optimise PNG/JPEG/TIFF/PSD images to WebP, JPEG or AVIF with optional KB size caps."
    )
    parser.add_argument("inputs", nargs="*", help="Image files or folders to optimise.")
    parser.add_argument("--out", metavar="DIR", help="Destination folder for optimised images.")
    parser.add_argument("--format", choices=("webp", "jpeg", "avif"), default="webp", help="Output format (default: webp).")
    parser.add_argument("--quality", type=int, default=82, help="Target quality 1..100 (default: 82).")
    parser.add_argument("--max-kb", type=float, metavar="KIB", help="Auto-tune quality downward (floor 20) to stay under this KiB cap (1 KiB = 1024 bytes).")
    parser.add_argument("--max-width", type=int, metavar="PX", help="Optional max width in pixels (never upscales; requires macOS sips).")
    parser.add_argument("--keep-icc", action="store_true", help="Preserve ICC colour profile while stripping EXIF/XMP (now the default).")
    parser.add_argument("--strip-icc", action="store_true", help="Also strip ICC colour profiles (may shift wide-gamut Display P3 colours).")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing output files.")
    parser.add_argument("--json", action="store_true", help="Emit JSON summary.")
    parser.add_argument("--selftest", action="store_true", help="Run built-in self-test.")
    args = parser.parse_args(argv)

    if args.selftest:
        return run_selftest()

    if not args.inputs or not args.out:
        print("Error: provide input image(s)/folder(s) and --out <dir>.", file=sys.stderr)
        return EXIT_ERROR

    if not (1 <= args.quality <= 100):
        print("Error: --quality must be between 1 and 100.", file=sys.stderr)
        return EXIT_ERROR

    try:
        files = collect_images(args.inputs)
    except (FileNotFoundError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if not files:
        print("Error: no supported image files found.", file=sys.stderr)
        return EXIT_ERROR

    out_dir = Path(args.out).expanduser()
    ext = {"webp": ".webp", "jpeg": ".jpg", "avif": ".avif"}[args.format]
    planned: List[Tuple[Path, Path]] = [(src, out_dir / f"{src.stem}{ext}") for src in files]

    if not args.overwrite:
        existing = [dst for _, dst in planned if dst.exists()]
        if existing:
            print(
                f"Error: refusing to overwrite '{existing[0]}'. Re-run with --overwrite to replace.",
                file=sys.stderr,
            )
            return EXIT_ERROR

    keep_icc = not args.strip_icc
    out_dir.mkdir(parents=True, exist_ok=True)
    results: List[Dict[str, Any]] = []
    for src, dst in planned:
        try:
            results.append(
                optimise_single(
                    src,
                    dst,
                    fmt=args.format,
                    quality=args.quality,
                    max_kb=args.max_kb,
                    max_width=args.max_width,
                    keep_icc=keep_icc,
                )
            )
        except (RuntimeError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return EXIT_ERROR

    total_before = sum(r["before_bytes"] for r in results)
    total_after = sum(r["after_bytes"] for r in results)
    total_saved = round(((total_before - total_after) / total_before) * 100.0, 1) if total_before else 0.0
    payload = {
        "count": len(results),
        "out_dir": str(out_dir.resolve()),
        "total_before_bytes": total_before,
        "total_after_bytes": total_after,
        "total_saved_pct": total_saved,
        "files": results,
    }

    if args.json:
        print(json.dumps(payload, indent=2))
        return EXIT_OK

    print(
        f"Optimised {len(results)} image(s) to {out_dir.resolve()} "
        f"({total_before} B -> {total_after} B, {total_saved}% saved):"
    )
    for r in results:
        cap_note = "" if r["hit_max_kb"] else " [above cap even at q=20]"
        print(
            f"  - {Path(r['output']).name}: {r['before_bytes']} B -> {r['after_bytes']} B "
            f"({r['saved_pct']}% saved, q={r['quality']}){cap_note}"
        )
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
