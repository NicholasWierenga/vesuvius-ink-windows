"""Check one complete local entry in disposable state. No network or browser."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from check_windows import read_plane, reference, require
from full_source import REVISION, SPECS, load_local
from panel import Panel
import numpy as np
from PIL import Image


def starts(length):
    """Include the far edge once, even when the last two views overlap."""
    yield from range(0, length - 512, 512)
    yield length - 512


def view(panel, x, y, style, origin, expected, surface):
    token, body = panel.window(x, y, 0)
    ct, base, trace, active = np.frombuffer(body, "u1").reshape(4, 512, 512)
    area = np.s_[y:y + 512, x:x + 512]
    require(np.array_equal(ct, reference(panel, x, y, surface)), "Direct CT decode differs")
    require(np.array_equal(base, style[area]), "Base Style A differs")
    require(np.array_equal(trace, origin[area]), "Original label differs")
    require(np.array_equal(active, expected[area]), "Active labels differ")
    return token


def check_export(panel, key, x, y, token, expected):
    folder = panel.state / panel.export(x, y, 0, token)["directory"]
    _, segment, name = key.split("/")
    info = json.loads((folder / f"{name}_mascara_corrida.json").read_bytes())
    require(info["dataset_path"] == key and info["source_segment"] == segment
            and info["segmento"] == name and info["source_grid"]["revision"] == REVISION
            and info["profundidad"] == 0 and info["layer"] == SPECS[key][-1],
            "Export source or depth differs")
    planes = {
        "classes": expected,
        "inklabels": (expected == 1).astype("u1") * 255,
        "supervision_mask": (expected < 2).astype("u1") * 255,
    }
    for role, pixels in planes.items():
        with Image.open(folder / f"{name}_{role}.png", formats=("PNG",)) as image:
            require(image.mode == "L" and np.array_equal(np.asarray(image), pixels),
                    f"Full {role} PNG differs")


def exercise(entry, state, original_only):
    key = "/".join(entry.parts[-3:])
    height, width, _, _, surface = SPECS[key]
    panel = Panel(entry, state, full_revision=REVISION)
    style = read_plane(entry / "labels/style_A.png")
    origin = read_plane(entry / "labels/origin_label.png")
    require(style.shape == origin.shape == (height, width), "Source grid differs")
    target = None
    for y in starts(height):
        for x in starts(width):
            token = view(panel, x, y, style, origin, style, surface)
            if not original_only and target is None:
                editable = style[y:y + 512, x:x + 512] < 2
                if editable.any():
                    row, col = divmod(int(editable.argmax()), 512)
                    target = x, y, token, row, col

    if original_only:
        check_export(panel, key, x, y, token, style)
        return ["original"]

    require(target is not None, "No editable pixel. Try --original-only.")
    x, y, token, row, col = target
    area = np.s_[y:y + 512, x:x + 512]
    changed = style.copy()
    changed[y + row, x + col] ^= 1
    saved = panel.save(x, y, 0, token, changed[area].tobytes())
    require(saved["changed"] == 1 and not saved["protected"], "Unexpected save")

    # Reopen the database with a fresh reader and cache in this Python process.
    del panel
    panel = Panel(entry, state, full_revision=REVISION)
    token = view(panel, x, y, style, origin, changed, surface)
    check_export(panel, key, x, y, token, changed)
    restored = panel.save(x, y, 0, token, style[area].tobytes())
    require(restored["changed"] == 1 and not restored["protected"], "Unexpected undo")
    token = view(panel, x, y, style, origin, style, surface)
    check_export(panel, key, x, y, token, style)
    return ["edited", "restored"]


def run(entry, scratch, original_only=False):
    entry = entry.absolute()
    # Authenticate the actual input path before creating any temporary files.
    load_local(entry, REVISION)
    require(not scratch.absolute().anchor.startswith(("//", "\\\\")), "Use local scratch")
    scratch = scratch.resolve(strict=True)
    require(not scratch.is_relative_to(entry.resolve().parents[2]),
            "Choose scratch outside the dataset")
    with TemporaryDirectory(prefix="ink-check-", dir=scratch) as state:
        exports = exercise(entry, Path(state), original_only)
    load_local(entry, REVISION)
    height, width = SPECS["/".join(entry.parts[-3:])][:2]
    return {"surface_pixels": height * width, "verified_exports": exports,
            "source_reverified": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, default=Path.cwd(),
                        help="Existing private directory outside the dataset (default: current directory)")
    parser.add_argument("--original-only", action="store_true",
                        help="Check the unmodified export without saving any edits")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.entry, args.scratch, args.original_only)))
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
