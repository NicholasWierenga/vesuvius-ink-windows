"""Offline, full-entry verification for the local Ink Windows panel.

Use an immutable directory on a local disk with exactly the three headers,
two label PNGs and all stored CT chunks. No links, previews or other styles.
The complete inventory is checked on each open. VerifiedViewport rechecks
the bytes it reads and may fill only keys absent from this verified set.
"""

import hashlib
import json
import os
from pathlib import Path
import stat


REVISION = "f27362f14f7c93902555164d56b6c1e2131c994a"

# Height, width, original label family, segment (row, column), stored surface.
# A null placement is unknown. Never use that as a segment origin of (0, 0).
SPECS = {
    "PHerc0306B/w074_retraced/w074_retraced": (4900, 7780, "hum9_others", None, 10),
    "PHerc0500P2/ir_500P2front/ir_500P2front": (2560, 2560, "ir_frag", None, 11),
    "PHerc0139/w041/w041": (3790, 4150, "hum9_0139", (1771, 500), 11),
    "PHerc0500P2/0500P2_20250825181859v/0500P2_20250825181859v":
        (3473, 2626, "retraced_9um", None, 11),
    "PHerc0139/w035/w035v": (2210, 2469, "retraced_9um", (623, 506), 11),
    "PHerc0139/w039/w039v": (1140, 2816, "retraced_9um", (3758, 2387), 11),
    "PHerc0139/w040/w040v": (5440, 6299, "retraced_9um", (586, 1490), 11),
    "PHerc0139/w030/w030v": (1831, 6114, "retraced_9um", (2284, 503), 11),
}

# vincentl065/herculaneum-ink-labels, REVISION above. Each pin authenticates
# the complete path-sorted manifest of the required subset for one entry.
PINS = {
    "PHerc0306B/w074_retraced/w074_retraced":
        "5317a2b189751dfc3e008b72c715e66418824faab0f2b5b4e9c099bf547b042b",
    "PHerc0500P2/ir_500P2front/ir_500P2front":
        "86fab2ee1a3861857c974605d124e68f01e8a12ddadb1e2907d69d6d2f4790f7",
    "PHerc0139/w041/w041":
        "0cc6f6ee9fd8e81fa2722cd01cb8d9bf8b5f44e6cf3b2f645a4d8ba075531564",
    "PHerc0500P2/0500P2_20250825181859v/0500P2_20250825181859v":
        "7746b6a847e739f69033125e8bf161f943e1fc072284b851ae3a1f78857e5d32",
    "PHerc0139/w035/w035v":
        "51cb3400274aa63afdd6f0d7963af37499a2e1e1ebbd3ecb18efdc013097da3d",
    "PHerc0139/w039/w039v":
        "723a6e1c6de2bbff8fb8cbb99215315f9d997c38f03d0e1686c721161be140ac",
    "PHerc0139/w040/w040v":
        "5a4c76a11acdab911b8915dec8ac9e5e8b3fe6dabe66d07cafb630b90c96ac13",
    "PHerc0139/w030/w030v":
        "f8140346b7ec26e7f04db54b74af3569c5fb90f4e9e2288eddcb02d281f6cb33",
}

_CREDITS = {
    "hum9_others": " Source prize image by Liam Warner and Nicola Bodill. Published rows already reversed.",
    "ir_frag": " Vesuvius Challenge infrared fragment mask registered to CT.",
    "hum9_0139": " Original tracing from the Vesuvius Challenge.",
    "retraced_9um": " Selected regions corrected by hand by the dataset authors.",
}
_HEADERS = {"provenance.json", "layers.zarr/.zarray", "layers.zarr/.zattrs"}


def _checked_stat(path, *, directory):
    info = path.lstat()
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (directory and not stat.S_ISDIR(info.st_mode))
            or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
        raise ValueError("Use local directories and regular files without links or aliases")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _names(folder, required, optional=frozenset()):
    _checked_stat(folder, directory=True)
    found = set()
    with os.scandir(folder) as entries:
        for item in entries:
            if item.name in found or (item.name not in required and item.name not in optional):
                raise ValueError("Unexpected name or layout in local entry")
            found.add(item.name)
    if not required <= found:
        raise ValueError("Incomplete local entry headers or labels")
    return found


def _snapshot(root, h, w):
    _names(root, {"provenance.json", "labels", "layers.zarr"})
    labels = _names(root / "labels", {"style_A.png", "origin_label.png"})
    keys = {f"0.{y}.{x}" for y in range((h + 255) // 256) for x in range((w + 255) // 256)}
    layers = _names(root / "layers.zarr", {".zattrs", ".zarray"}, keys)
    if not layers & keys:
        raise ValueError("Missing CT chunks")
    names = ["provenance.json", *("labels/" + s for s in labels), *("layers.zarr/" + s for s in layers)]
    return {name: _checked_stat(root / name, directory=False) for name in sorted(names)}


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate header field")
    return obj


def _expect(obj, **fields):
    # JSON comparison distinguishes integer zero from false and from 0.0.
    for key, value in fields.items():
        if (type(obj) is not dict or key not in obj or
                json.dumps(obj[key], sort_keys=True) != json.dumps(value, sort_keys=True)):
            raise ValueError(f"Unexpected or missing field in pinned source: {key}")


def _validate_headers(raw, key):
    h, w, family, offset, surface = SPECS[key]
    scroll, segment, entry = key.split("/")
    p, z, a = (json.loads(raw[name], object_pairs_hook=_unique)
               for name in ("provenance.json", "layers.zarr/.zarray", "layers.zarr/.zattrs"))
    _expect(z, shape=[21, h, w], chunks=[21, 256, 256], dtype="|u1", zarr_format=2,
            fill_value=0, order="C", filters=None, dimension_separator=".",
            compressor=dict(id="blosc", cname="zstd", clevel=5, shuffle=2, blocksize=0))
    _expect(a, surface_layer_in_this_array=surface, um_per_px=9.362,
            layers_from_source=[10, 31] if surface == 10 else [3, 24],
            source_layers=41 if surface == 10 else 28)
    _expect(p, dataset="ink-labels-clean", scroll=scroll, segment=segment, entry=entry,
            size_hw=[h, w], position_in_segment_yxhw=None if offset is None else [*offset, h, w],
            um_per_px=9.362, sonar_exam_region=False,
            license="CC BY-NC 4.0 (Vesuvius Challenge scan data and derived labels)",
            class_values={"0": "sure background", "1": "sure ink", "2": "ignore", "255": "outside papyrus"})
    _expect(p.get("origin_label"), family=family)
    _expect(p.get("scan_layers"), layers_included=True)
    sources = p.get("agreement_sources")
    _expect(sources.get("origin_label") if isinstance(sources, dict) else None,
            origin=entry, role="truth", type="label", weights_sha256=None)


def load_local(entry: Path, revision: str) -> tuple[dict, list[int], str]:
    """Return VerifiedViewport inventory, starting [x, y] and extra credit.

    Pass the original path before resolving it. Fail closed on ValueError or
    OSError. This mode has no fallback to a synthetic entry or partial copy.
    """
    root = Path(entry).absolute()
    key = "/".join(root.parts[-3:])
    if revision != REVISION or key not in PINS or key not in SPECS:
        raise ValueError("Unsupported full-entry path or revision")
    if ".." in root.parts or root.anchor.startswith(("//", "\\\\")):
        raise ValueError("Supply a direct local entry path")
    for parent in reversed(root.parents):
        _checked_stat(parent, directory=True)
    _checked_stat(root, directory=True)
    if root.resolve(strict=True).parts[-3:] != root.parts[-3:]:
        raise ValueError("Entry path spelling differs from the actual directory")

    h, w, family, _, _ = SPECS[key]
    files = _snapshot(root, h, w)
    inventory, headers, rows = {}, {}, []
    for name, (_, _, size, _, _) in files.items():
        chunk = name.startswith("layers.zarr/0.")
        limit = 21 * 256 * 256 + 16 if chunk else (16384 if name in _HEADERS else 1 << 20)
        if not 0 < size <= limit:
            raise ValueError(f"Invalid payload length for {name}")
        with (root / name).open("rb") as stream:
            data = stream.read(size + 1)
        if len(data) != size:
            raise ValueError("Source changed during verification")
        if name in _HEADERS:
            headers[name] = data
        # Only at this revision, Git CT objects are <=89533 bytes, LFS CT
        # objects >=105407. Both PNGs are LFS at any size. The pin below
        # independently checks the algorithm, path, size and object ID.
        if name in _HEADERS or (chunk and size < 100_000):
            algorithm = "git-blob-sha1"
            oid = hashlib.sha1(f"blob {size}\0".encode() + data).hexdigest()
            inventory[name] = {"size": size, "oid": oid}
        else:
            algorithm = "sha256"
            oid = hashlib.sha256(data).hexdigest()
            inventory[name] = {"size": size, "lfs": {"oid": oid}}
        rows.append([key + "/" + name, size, algorithm, oid])

    manifest = json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    if hashlib.sha256(manifest).hexdigest() != PINS[key]:
        raise ValueError("Incomplete, modified or mixed source at the requested revision")
    if files != _snapshot(root, h, w):
        raise ValueError("Source changed during verification")
    _validate_headers(headers, key)
    start = [(n // 512 - 1) * 256 for n in (w, h)]
    return inventory, start, _CREDITS[family]
