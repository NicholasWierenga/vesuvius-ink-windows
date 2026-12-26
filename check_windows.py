"""Non-visual integration check on a prepared local entry. No downloads or model.

Use a NEW empty working path separate from the immutable dataset.
Temporary label changes are diagnostic only. Never submit them as corrections.
"""
from pathlib import Path
from argparse import ArgumentParser
import gc
import json

from panel import Panel, RECORDS
import numpy as np
from numcodecs import Blosc
from PIL import Image


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read_plane(path):
    with Image.open(path) as image:
        return np.asarray(image).copy()


def reference(panel, x, y, layer):
    """Read a 512px square from raw storage without the window cache."""
    source = panel.v
    cc = json.loads(source._read(source._root / "layers.zarr" / ".zarray", 1 << 20))
    require(cc["chunks"] == [21, 256, 256], "Requires a 21 × 256 × 256 layout")
    codec = Blosc.from_config({k:v for k,v in cc["compressor"].items() if k != "id"})
    out = np.zeros((512,512), dtype="u1")
    for i in range(y//256, (y+511)//256+1):
        for j in range(x//256, (x+511)//256+1):
            name = f"layers.zarr/0.{i}.{j}"
            r0, c0 = max(y,256*i), max(x,256*j)
            r1, c1 = min(y+512,256*(i+1)), min(x+512,256*(j+1))
            if source.reference and name not in source.reference:
                out[r0-y:r1-y, c0-x:c1-x] = cc["fill_value"]
                continue
            block = np.frombuffer(codec.decode(source._read(source._root / name, 4 << 20)),
                                  "u1").reshape(21,256,256)
            out[r0-y:r1-y, c0-x:c1-x] = block[layer, r0-256*i:r1-256*i, c0-256*j:c1-256*j]
    return out


def run(entry, state):
    ident = "/".join(entry.parts[-3:])
    real = ident in RECORDS and RECORDS[ident][0] in (0,1)
    require(real or ident == "PHercDemo/Fibers/PracticeInk", "Choose a documented large entry or practice")
    require(not state.exists() and not state.is_symlink(), "Use a fresh state path")
    p = Panel(entry, state)
    v = p.v
    h,w = v.height, v.width
    x,y = p.start
    require(x+768 <= w and y+512 <= h, "Need two overlapping windows")
    initial = read_plane(entry / "labels/style_A.png")
    original = read_plane(entry / "labels/origin_label.png")
    expect = initial.copy()
    edits = 0
    windows = [(x,y,0), (x,y,-1), (x,y,1), (x+256,y,0), (w-512,h-512,0), (x,y,0)]
    for n,(a,b,c) in enumerate(windows):
        if n == 5:
            # Reopen the persisted database and start a reader with an empty CT cache.
            del p,v
            gc.collect()
            p = Panel(entry,state)
            v = p.v
        rev, body = p.window(a,b,c)
        ct, base, origin, current = np.frombuffer(body, "u1").reshape(4,512,512)
        area = np.s_[b:b+512, a:a+512]
        require(np.array_equal(ct, reference(p,a,b,v.surface+c)), "CT differs")
        require(np.array_equal(base, initial[area]), "Style A changed")
        require(np.array_equal(origin, original[area]), "Original tracing changed")
        require(np.array_equal(current, (expect if c==0 else initial)[area]), "Wrong edited class")
        if n in (0,3):
            candidates = np.argwhere(base[:,256:] < 2)
            require(len(candidates)>0, "No eligible test pixel")
            row,col = map(int,candidates[0])
            col += 256
            after = current.copy()
            after[row,col] = 1-int(after[row,col])
            expect[b+row,a+col] = after[row,col]
            saved = p.save(a,b,c,rev,after.tobytes())
            require(saved["changed"]==1 and not saved["protected"], "Unexpected write")
            edits += 1
    f = state / p.export(x,y,0,rev)["directory"]
    expected = [("classes",expect), ("inklabels",(expect==1).astype("u1")*255),
                ("supervision_mask",(expect<2).astype("u1")*255)]
    for role, mask in expected:
        image = read_plane(f / (entry.name + "_" + role + ".png"))
        require(np.array_equal(image, mask), role + " export differs")
    require(np.count_nonzero(expect != initial) == edits == 2, "Edit count differs")
    require(np.array_equal(read_plane(entry / "labels/style_A.png"), initial), "Source changed")
    return {"grid_positions":h*w, "ct_positions":6*512*512, "edits":edits,
            "unexpected_changes":0, "export_planes_checked":3}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--entry", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.entry.resolve(strict=True), args.state.absolute())))
