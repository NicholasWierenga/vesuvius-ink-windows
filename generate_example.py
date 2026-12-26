"""Build a local practice volume for Ink Viewer windows. No scan or network needed."""
from pathlib import Path
import argparse
import json
import os
import tempfile

for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "BLOSC_NTHREADS"):
    os.environ[key] = "1"

import numpy as np
from numcodecs import Blosc, blosc
from PIL import Image

ENTRY = "PHercDemo/Fibers/PracticeInk"
WIDTH, HEIGHT = 2033, 1649
D, TILE = 21, 256


def pattern(x, y):
    """Known layer, four annotation classes and a small planted correction."""
    # Fixed wavy strokes repeat on an irregular grid. The first one crosses (312,252).
    u, v = x % 520, y % 410
    phase = (x // 520 * 1.8 + y // 410) % 5
    curve = 252 + 70 * np.sin((u - 312) / 51 + phase) + 9 * np.sin((u - 312) / 13)
    distance = np.hypot((u-226)/1.38, v-148)
    angle = np.arctan2(v-148, u-226)
    d = np.minimum(np.where((u>74) & (u<466), np.abs(v - curve), 500),
                   np.where((angle < 2.15) & (angle > -2.9),
                            np.abs(distance - 88 - 4*np.sin(angle*4 + phase)), 500))
    d = np.minimum(d, np.abs(np.hypot(u-411, v-96) - 24))
    ink = d < 7 + 1.8*np.sin(x/27 + y/17)
    outside = ((x < 24 + 10*np.sin(y/59) + 4*np.sin(y/12)) |
               (y < 18 + 6*np.cos(x/34)) | (x >= WIDTH-15) | (y >= HEIGHT-20) |
               (np.abs(x - 1377 - 7*np.sin(y/21)) < 9 + y/94) |
               (np.hypot((x-79)*1.8,y-374) < 26))
    origin = np.full(x.shape, 2, dtype='u1')
    origin[d < 28] = 0
    origin[ink] = 1
    origin[outside] = 255
    initial = origin.copy()
    initial[((x-312)**2 + (y-252)**2 <= 7**2) & (origin == 1)] = 0
    return origin, initial


def planes(x, y, origin):
    # The offset is illustrative. These are test values, not a CT forward model.
    a = y + 16*np.sin((x+y/9)/126) + 1.6*np.cos((x-y)/37)
    b = x + 10*np.sin((y+x/13)/85) + 2*np.cos(y/24)
    fibers = (23*np.sin(a/3.7) + 9*np.sin(a/.95) + 27*np.cos(a/13.6))
    crossed = 18*np.cos(b/4.8) + 12*np.cos(b/1.22)
    # Pointwise pseudo-texture is independent of chunk boundaries.
    grain = ((x*37 + y*701 + 17*x*y + (x//3)*107) % 59) - 29
    intensity = 121 + 11*np.sin(x/47+y/126) + 13*np.cos(y/81)
    t = np.sin(x/143)*.6 - np.cos(y/180)*.8
    ink = (origin == 1)
    block = np.empty((D,TILE,TILE), dtype=np.uint8)
    for k in range(D):
        q = (k - 10) - t
        layer = (intensity + grain*.7 + fibers*np.exp(-((q+2)/3.5)**2) +
                 crossed*np.exp(-((q-3)/4)**2) + ink*74*np.exp(-(q/2.1)**2))
        block[k] = np.where(origin == 255, 0, np.clip(layer, 1, 255)).astype(np.uint8)
    return block


def build(root):
    path = root / ENTRY
    labels = path / 'labels'
    labels.mkdir(parents=True)
    zarr = path / 'layers.zarr'
    zarr.mkdir()
    blosc.set_nthreads(1)
    codec = Blosc(cname='zstd', clevel=1, shuffle=0)
    header = dict(shape=[D,HEIGHT,WIDTH], chunks=[D,TILE,TILE], dtype="|u1",
                  order="C", fill_value=0, zarr_format=2, compressor=codec.get_config(),
                  filters=None, dimension_separator=".")
    attrs = dict(surface_layer_in_this_array=10, source_layers=D, layers_from_source=[0,D])
    for filename, record in [('.zarray', header),('.zattrs', attrs)]:
        (zarr / filename).write_text(json.dumps(record), encoding='utf8')
    (root / 'entries.csv').write_text(
        f"path,family,sonar_exam\n{ENTRY},synthetic,False\n", encoding='utf8')
    masks = np.empty((2,HEIGHT,WIDTH), dtype='u1')
    yy, xx = np.indices((TILE,TILE), dtype=np.int32)
    for top in range(0,HEIGHT,TILE):
        for left in range(0,WIDTH,TILE):
            x, y = xx + left, yy + top
            o, a = pattern(x, y)
            w, h = min(TILE,WIDTH-left),min(TILE,HEIGHT-top)
            masks[0,top:top+h,left:left+w] = o[:h,:w]
            masks[1,top:top+h,left:left+w] = a[:h,:w]
            data = planes(x, y, o)
            (zarr / f"0.{top//TILE}.{left//TILE}").write_bytes(codec.encode(data))
    for m, name in zip(masks, ('origin_label.png','style_A.png')):
        if set(np.unique(m)) != {0,1,2,255}:
            raise ValueError("Unexpected label classes")
        Image.fromarray(m).save(labels / name)
    if masks[0,252,312] != 1 or masks[1,252,312] != 0:
        raise ValueError("Missing practice spot")


def create(path):
    target=Path(path).absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError("Choose a new example folder, or reopen the existing one")
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="practice-") as tmp:
        fresh = Path(tmp) / "dataset"
        build(fresh)
        fresh.rename(target)
    return target / ENTRY


if __name__=="__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder', type=Path, help='new dataset directory')
    entry=create(ap.parse_args().folder)
    print(f"Practice entry created at {entry}")
    print("Compare (312, 252) with the reference on the surface layer.")
