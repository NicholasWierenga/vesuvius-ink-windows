"""Authenticate bounded directory listings for the eight Ink Windows entries.

No I/O here. The caller supplies all three unpaginated tree responses from
the pinned revision and independently verifies fetched bytes and headers.
Only objects in full_source's selected manifest are returned. Xet routing
hints and auxiliary files are never sources of content identity.
"""

from collections.abc import Mapping
import hashlib
import json
import re

import full_source


SUFFIXES = ("", "labels", "layers.zarr")
PAGE_LIMIT = 256 * 1024

_ROOT = {"labels", "layers.zarr", "preview.jpg", "provenance.json"}
_LABELS = {"origin_label.png", "style_A.png"}
_OTHER_LABELS = {"reasons.png", "style_B.png", "style_C.png", "style_D.png", "style_E.tif"}
_ARRAY = {".zattrs", ".zarray"}
_FIELDS = {"path", "type", "size", "oid"}
_GIT = re.compile("[0-9a-f]{40}")
_SHA256 = re.compile("[0-9a-f]{64}")


def _require(condition):
    if not condition:
        raise ValueError("Invalid or incomplete pinned source listing")


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _size_token(token):
    # Only nonnegative integer sizes occur in these tree responses.
    _require(len(token) <= 8 and token.isascii() and token.isdecimal())
    return int(token)


def _page(raw, prefix, required, optional=()):
    _require(type(raw) is bytes and 0 < len(raw) <= PAGE_LIMIT)
    try:
        rows = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                          parse_float=_size_token, parse_constant=_size_token,
                          parse_int=_size_token)
    except (ValueError, RecursionError) as error:
        raise ValueError("Malformed source listing") from error
    _require(type(rows) is list and len(required) <= len(rows) <= len(required) + len(optional))
    result = {}
    for row in rows:
        _require(type(row) is dict and _FIELDS <= row.keys())
        path = row["path"]
        _require(type(path) is str and path.startswith(prefix))
        name = path[len(prefix):]
        _require(name not in result and (name in required or name in optional))
        _require(type(row["oid"]) is str and _GIT.fullmatch(row["oid"]))
        _require(type(row["size"]) is int)
        result[name] = row
    _require(required <= result.keys())
    return result


def _git_id(kind, body):
    return hashlib.sha1(f"{kind} {len(body)}\0".encode("ascii") + body).hexdigest()


def _check_subtree(parent, children):
    _require(parent.keys() == _FIELDS and parent["type"] == "directory" and parent["size"] == 0)
    # Both directories contain regular, non-executable files only. Git
    # tree entries use pointer blob IDs for LFS, not the payload hashes.
    body = bytearray()
    for name in sorted(children):
        body.extend(b"100644 " + name.encode("ascii") + b"\0")
        body.extend(bytes.fromhex(children[name]["oid"]))
    _require(_git_id("tree", body) == parent["oid"])


def _file(row, *, lfs, limit):
    size = row["size"]
    _require(row["type"] == "file" and 0 < size <= limit)
    if not lfs:
        _require(row.keys() == _FIELDS)
        return {"size": size, "oid": row["oid"]}

    _require(row.keys() == _FIELDS | {"lfs", "xetHash"})
    _require(type(row["xetHash"]) is str and _SHA256.fullmatch(row["xetHash"]))
    info = row["lfs"]
    _require(type(info) is dict and info.keys() == {"oid", "size", "pointerSize"})
    _require(type(info["size"]) is int and info["size"] == size)
    oid = info["oid"]
    _require(type(oid) is str and _SHA256.fullmatch(oid))
    pointer = ("version https://git-lfs.github.com/spec/v1\n"
               f"oid sha256:{oid}\nsize {size}\n").encode("ascii")
    _require(type(info["pointerSize"]) is int and info["pointerSize"] == len(pointer))
    _require(_git_id("blob", pointer) == row["oid"])
    return {"size": size, "lfs": {"oid": oid}}


def authenticate(key: str, revision: str, pages: Mapping[str, bytes]) -> dict:
    """Rebuild and pin the complete selected inventory or raise ValueError.

    Missing CT paths inside the logical grid may represent fill only after
    authenticating and validating the source headers. A failed read of a
    listed object is always an error.
    """
    _require(type(key) is str and key in full_source.SPECS and key in full_source.PINS)
    _require(type(revision) is str and revision == full_source.REVISION)
    _require(isinstance(pages, Mapping) and set(pages) == set(SUFFIXES))
    h, w = full_source.SPECS[key][:2]
    grid = {f"0.{y}.{x}" for y in range((h + 255) // 256) for x in range((w + 255) // 256)}
    top = _page(pages[""], key + "/", _ROOT)
    labels = _page(pages["labels"], key + "/labels/", _LABELS | _OTHER_LABELS)
    layers = _page(pages["layers.zarr"], key + "/layers.zarr/", _ARRAY, grid)
    _require(len(layers) > len(_ARRAY))
    _check_subtree(top["labels"], labels)
    _check_subtree(top["layers.zarr"], layers)

    # Extra listings are structurally checked but are outside the Ink Windows pin.
    _file(top["preview.jpg"], lfs=True, limit=2 << 20)
    inventory = {"provenance.json": _file(top["provenance.json"], lfs=False, limit=16384)}
    for name, row in labels.items():
        info = _file(row, lfs=True, limit=(1 if name in _LABELS else 2) << 20)
        if name in _LABELS:
            inventory["labels/" + name] = info
    for name, row in layers.items():
        chunk = name in grid
        inventory["layers.zarr/" + name] = _file(
            row, lfs=chunk and row["size"] >= 100_000,
            limit=21 * 256 * 256 + 16 if chunk else 16384,
        )

    rows = []
    for name in sorted(inventory):
        info = inventory[name]
        algorithm = "sha256" if "lfs" in info else "git-blob-sha1"
        rows.append([key + "/" + name, info["size"], algorithm, info.get("lfs", info)["oid"]])
    canonical = json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    if hashlib.sha256(canonical).hexdigest() != full_source.PINS[key]:
        raise ValueError("Source listing differs from the pinned complete manifest")
    return {name: inventory[name] for name in sorted(inventory)}
