# Mission: Slurp! — Zero-G Ramen

[![make.fun · u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8](https://make.fun/badge/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8.svg)](https://make.fun/c/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8)
[![rank](https://make.fun/badge/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/yuyan5319-crypto/makefun-u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/rank.svg)](https://make.fun/c/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8)
[![reward](https://make.fun/badge/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/yuyan5319-crypto/makefun-u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/reward.svg)](https://make.fun/c/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8)

A cheerful corgi in a tiny astronaut suit floats beside a porthole
overlooking Earth, eyes closed in bliss, slurping instant ramen with
chopsticks while the noodles escape in zero gravity — one heroic
strand even orbits the helmet like a tiny Saturn ring. The egg and
the narutomaki have already drifted away. Mission status: slurp.

## How it works

`main.py` draws the whole 1024×1024 picture by hand with nothing but
the Python standard library: a small scanline rasteriser (ellipses,
polygons, capsules, Catmull-Rom curves, a 5×7 bitmap font) renders
the scene supersampled 2×, box-downscales it, and encodes the PNG
with `zlib`/`struct`. No Pillow, no fonts, no network, no API keys —
it reproduces anywhere Python 3 runs.

```sh
python3 main.py            # writes /output/entry.png
MAKEFUN_OUTPUT_DIR=. python3 main.py   # or wherever you like
```

The program self-checks the gate before writing: whole PNG,
1024×1024, at most 1 MiB.
