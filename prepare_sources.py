"""Set up the original editor dependency or a metadata inventory. No scan download."""
from __future__ import annotations

import argparse
import json
import tempfile
import urllib.request
from pathlib import Path

from panel import CORE, CORE_HASH, RECORDS, REV, ROOT, sha

LICENSE_HASH = "e9704ae3d74fd1b4b8db9893189b66f50499a27f7c6c6477650c8707dbe35af6"
UP = ROOT / "upstream/ink-viewer"
TREE = "https://huggingface.co/api/datasets/vincentl065/herculaneum-ink-labels/tree/" + REV + "/"
NAMES = {record.split("/")[-1]: record for record in RECORDS}
EDITOR_REV = "e2d88f0d312a1aa3ab8020926ca0302295798395"


def put(path: Path, payload: bytes):
    if not path.resolve().is_relative_to(ROOT):
        raise ValueError("The output must stay inside this project.")
    if path.exists():
        if path.read_bytes() != payload:
            raise FileExistsError(f"Refusing to overwrite {path.name}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as out:
        out.write(payload)


def supply(checkout: Path):
    # Read the unmodified LF bytes. Never run code from the supplied checkout.
    source = (checkout / CORE.relative_to(UP)).read_bytes()
    notice = (checkout / "LICENSE").read_bytes()
    if sha(source) != CORE_HASH or sha(notice) != LICENSE_HASH:
        raise ValueError("Expected Ink Viewer e2d88f0d with original LF line endings.")
    put(UP / "LICENSE", notice)
    put(CORE, source)
    print("Verified the local annotation core and its MIT license.")


def fetch_editor():
    """Fetch only the named upstream module and its license on explicit request."""
    prefix = f"https://raw.githubusercontent.com/LimeGS/ink-viewer/{EDITOR_REV}/"
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".editor-") as folder:
        checkout = Path(folder)
        for relative in (Path("LICENSE"), CORE.relative_to(UP)):
            url = prefix + relative.as_posix()
            with urllib.request.urlopen(url, timeout=30) as response:
                if response.geturl() != url:
                    raise ValueError("Expected the pinned original source")
                data = response.read(131073)
            if len(data) > 131072:
                raise ValueError("Unexpected editor file size")
            target = checkout / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
        supply(checkout)


def metadata(name: str):
    """Only the three public directory listings for the requested record."""
    record = NAMES[name]
    index, expected, *_ = RECORDS[record]
    files = []
    for suffix in ("", "/labels", "/layers.zarr"):
        url = TREE + record + suffix
        with urllib.request.urlopen(url, timeout=30) as response:
            if response.geturl() != url or 'rel="next"' in response.headers.get("Link", ""):
                raise ValueError("Unexpected redirect or paginated listing.")
            data = response.read(1048577)
        if len(data) > 1048576:
            raise ValueError("Oversized listing.")
        for item in json.loads(data):
            if item["type"] == "file" and (
                suffix == "/layers.zarr"
                or item["path"].split("/")[-1] in {"style_A.png", "origin_label.png", "provenance.json"}
            ):
                files.append(item)
    payload = json.dumps(files, indent=1).encode("utf-8")
    if sha(payload) != expected:
        raise ValueError("Listing differs from the pinned inventory. No inventory was installed.")
    put(ROOT / f"evidence/files{index}.json", payload)
    print("Verified the requested metadata. No label images or CT blocks were fetched.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choose = parser.add_mutually_exclusive_group(required=True)
    choose.add_argument("--viewer", type=Path, help="Existing Ink Viewer checkout at e2d88f0")
    choose.add_argument("--fetch-editor", action="store_true",
                        help="Download the pinned editor module and MIT license from upstream")
    choose.add_argument("--metadata", choices=sorted(NAMES),
                        help="Fetch public directory listings for this one pinned entry")
    opts = parser.parse_args()
    if opts.fetch_editor:
        fetch_editor()
    elif opts.viewer is not None:
        supply(opts.viewer)
    else:
        metadata(opts.metadata)


if __name__ == "__main__":
    main()
