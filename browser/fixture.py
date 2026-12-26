"""Generate a synthetic Zarr v2/PNG recording. No network, no real records."""
import csv
import hashlib
import json
import struct
import zlib
from pathlib import Path

SCROLL, SEGMENT, ENTRY = "PHercDemo", "simulated", "fixture01"
REL = f"{SCROLL}/{SEGMENT}/{ENTRY}"
W, H, Z, TILE, SURFACE = 4097, 3911, 21, 256, 10
assert W * H > 16_000_000 and W * H * Z > 64 * 2**20

# Class-state boundaries recur at each 256-pixel chunk, leaving interior marks
# that are safe for brush tests. The outer margin and a stripe are immutable.
def class_at(x, y):
    if x < 7 or y < 7 or x >= W - 7 or y >= H - 7 or 208 <= x % TILE < 224:
        return 255
    if 128 <= x % TILE < 208:
        return 2
    return int(64 <= x % TILE < 128 or 100 <= y % TILE < 106)


def ct_at(x, y, z):
    return (x + 3*y + 17*z + 11*(x//TILE) + 13*(y//TILE)) % 256


def png_chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def label_png(origin=False):
    row_by_band = {}
    def scanline(y):
        band = -1 if not 7 <= y < H - 7 else int(100 <= y % TILE < 106)
        if band not in row_by_band:
            values = bytes(class_at(x,y) for x in range(W))
            if origin:
                values = values.translate(bytes.maketrans(b"\x00\x01", b"\x01\x00"))
            row_by_band[band] = bytes([0]) + values
        return row_by_band[band]

    enc = zlib.compressobj(4)
    data = b"".join(enc.compress(scanline(y)) for y in range(H)) + enc.flush()
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", W,H,8,0,0,0,0))
            + png_chunk(b"IDAT", data) + png_chunk(b"IEND", b""))


def hash_tree(root):
    sha = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            sha.update(p.relative_to(root).as_posix().encode())
            sha.update(p.read_bytes())
    return sha.hexdigest()


def make(root: Path):
    root.mkdir(parents=True, exist_ok=False)
    meta = dict(scroll=SCROLL,segment=SEGMENT,entry=ENTRY,path=REL,role="reference",
                sonar_exam="False",quality="5",family="synthetic",height=H,width=W)
    with (root/"entries.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=meta.keys())
        writer.writeheader()
        writer.writerow(meta)
    labels = root/REL/"labels"
    labels.mkdir(parents=True)
    (labels/"style_A.png").write_bytes(label_png())
    (labels/"origin_label.png").write_bytes(label_png(origin=True))
    arr = root/REL/"layers.zarr"
    arr.mkdir()
    from numcodecs import Blosc, blosc as b
    b.set_nthreads(1)
    codec = Blosc(cname="zstd", clevel=1, shuffle=0)
    compressor, encode = codec.get_config(), codec.encode
    (arr/".zarray").write_text(json.dumps(dict(
        shape=[Z,H,W],chunks=[Z,TILE,TILE],dtype="|u1",order="C",fill_value=0,
        zarr_format=2, compressor=compressor, filters=None, dimension_separator="."
    )), encoding="utf8")
    (arr/".zattrs").write_text(json.dumps(dict(
        surface_layer_in_this_array=SURFACE, um_per_px=9.362,
        source_layers=64, layers_from_source=[21,42]
    )), encoding="utf8")
    ring = bytes(range(TILE))*2
    rows = [ring[i:i+TILE] for i in range(TILE)]
    for yy in range(0, H, TILE):
        for xx in range(0, W, TILE):
            if (xx,yy) == (768,512):
                # A deliberately incomplete synthetic region, never visited
                # on the successful path. The panel must surface a read error.
                continue
            tw, th = min(W-xx,TILE), min(H-yy,TILE)
            block_rows = rows if tw == TILE else [r[:tw].ljust(TILE, b"\0") for r in rows]
            zero = bytes(TILE)
            chunk = b"".join(
                block_rows[ct_at(xx,yy+y,z)] if y < th else zero
                for z in range(Z) for y in range(TILE)
            )
            (arr/f"0.{yy//TILE}.{xx//TILE}").write_bytes(encode(chunk))
    return hash_tree(root)


def check_export(dataset, state, edits):
    import numpy as np
    from PIL import Image

    runs = [p for p in (state/"exports").iterdir() if p.is_dir()]
    assert len(runs) == 1, "Expected one complete export"
    folder, = runs

    def member(suffix):
        p, = folder.glob("*_" + suffix)
        return p

    pngs = {"input":dataset/REL/"labels/style_A.png"}
    pngs.update({k:member(k+".png") for k in ("classes","inklabels","supervision_mask")})
    imgs = {name:Image.open(path) for name,path in pngs.items()}
    assert all(im.size == (W,H) and im.mode == "L" for im in imgs.values())
    info = json.loads(member("mascara_corrida.json").read_text(encoding="utf-8"))
    assert (info["ancho"], info["alto"], info["profundidad"]) == (W,H,0)
    assert (info["layer"],info["render_layer"]) == (SURFACE,21+SURFACE)
    assert info["source_grid"]["revision"] == "synthetic"
    assert info["segmento"] == ENTRY and info.get("recorte") is None
    assert info["orientacion"]["correccion"] == [0,0,0]
    assert info["b22"]["generation"] == 2  # one save in each overlapping window
    for name in ("inklabels","supervision_mask"):
        assert json.loads(imgs[name].info["vesuvius:mascara_corrida"]) == info
    cid = json.loads(imgs["classes"].info["vesuvius:mascara_corrida"])
    assert cid["par_id"] == info["par_id"] and cid["b22"] == info["b22"]
    changed, diff_classes, diff_ink, diff_sup, ignore, outside = [0]*6
    for top in range(0, H, 64):
        bottom = min(top+64,H)
        parts = {k:np.asarray(im.crop((0,top,W,bottom))) for k,im in imgs.items()}
        exp = parts["input"].copy()
        for x,y,label in edits:
            if top <= y < bottom:
                assert exp[y-top,x] in {0,1} and exp[y-top,x] != label
                exp[y-top,x] = label
        changed += np.count_nonzero(parts["classes"] != parts["input"])
        ignore += np.count_nonzero(parts["input"] == 2)
        outside += np.count_nonzero(parts["input"] == 255)
        diff_classes += np.count_nonzero(parts["classes"] != exp)
        diff_ink += np.count_nonzero(parts["inklabels"] != (exp == 1).astype("u1")*255)
        diff_sup += np.count_nonzero(parts["supervision_mask"] != (exp < 2).astype("u1")*255)
    for im in imgs.values():
        im.close()
    report = dict(generation=info["b22"]["generation"], pair_metadata_match=True, pixels=W*H, ignore=int(ignore), outside=int(outside), changed=int(changed),
                  class_errors=int(diff_classes), ink_errors=int(diff_ink), supervision_errors=int(diff_sup),
                  bytes=sum(p.stat().st_size for p in folder.iterdir() if p.is_file()))
    assert changed == len(edits) and diff_classes == diff_ink == diff_sup == 0, report
    return report


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("scratch", type=Path)
    parser.add_argument("--check", type=json.loads)
    args = parser.parse_args()
    base = args.scratch.resolve(strict=True)
    data = base / "synthetic"
    if args.check is not None:
        print(json.dumps(check_export(data, base/"state", args.check)))
    else:
        print(make(data))
