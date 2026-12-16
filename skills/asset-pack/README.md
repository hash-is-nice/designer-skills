# asset-pack

Batch resize and aspect-safe centre-crop master artwork into exact favicon, social media, web and custom asset packs.

- Zero `pip` dependencies (Python 3.8+ stdlib + macOS built-in `sips`)
- Built-in presets: `favicon` (including multi-size `favicon.ico`), `social` (OG, X/Twitter, Instagram 1:1 & 4:5, TikTok/Reels 9:16), `web` (1920w, 1200w, 600w)
- Centre-crops to exact aspect ratio before resampling (never stretches artwork) and flags any upscaled outputs
- Writes `asset-pack-manifest.json` alongside exports

## Usage

```bash
# List presets
python3 skills/asset-pack/scripts/asset_pack.py --list-presets

# Export favicons and social media cards
python3 skills/asset-pack/scripts/asset_pack.py master.png --preset favicon --preset social --out ./exports

# Run built-in self-test
python3 skills/asset-pack/scripts/asset_pack.py --selftest
```

## Licence

MIT-licensed (see repository `LICENSE`). Runs completely locally with no network calls.
