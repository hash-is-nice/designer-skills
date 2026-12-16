# asset-pack

Drop in one master image and export all the annoying sizes in one go: favicons (including a real multi-size `favicon.ico` packed with 16 px and 32 px PNGs), Open Graph and X cards, Instagram square and 4:5 portrait, TikTok/Reels 9:16 vertical, responsive web widths, or any custom `WIDTHxHEIGHT` crop.

It uses macOS built-in `sips` (no `pip` installs), centre-crops to the exact aspect ratio before resizing so artwork never stretches, warns you in `asset-pack-manifest.json` if any output had to be upscaled, and refuses to overwrite existing files unless you pass `--overwrite`.

## Usage

```bash
# See all built-in presets and sizes
python3 skills/asset-pack/scripts/asset_pack.py --list-presets

# Export favicons and social cards from one master
python3 skills/asset-pack/scripts/asset_pack.py master.png --preset favicon --preset social --out ./exports

# Custom cover crops
python3 skills/asset-pack/scripts/asset_pack.py master.png --size 1200x630 --size 1080x1920 --out ./exports

# Self-test
python3 skills/asset-pack/scripts/asset_pack.py --selftest
```

## Licence

MIT (see `LICENSE`). macOS only (uses built-in `sips`), runs locally.
