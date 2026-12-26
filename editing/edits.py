"""Local, sparse ink-label corrections on the original pixel grid.

The caller supplies *unedited* labels for each window. Bind identity to the
dataset revision, entry path, label digest/style and surface index. Coordinates
are (x, y) from the top left, c is the CT offset from that surface, and arrays
are H x W uint8. Keep the SQLite file outside the read-only dataset.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import struct
import uuid
import zlib
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

import numpy as np

PIXELS = 1024**2
NATIVE_LIMIT = 64 * 2**20
TILE = 128
KEEP = 255  # tile marker for unchanged pixels; class 255 is never an edit
PNG_META = "vesuvius:mascara_corrida"
_APP_ID = 0x42323231  # B221


class StaleEdit(ValueError):
    """This source, depth, window or generation differs from the one opened."""


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _check(array, shape=None, *, binary=False):
    if (
        not isinstance(array, np.ndarray)
        or array.dtype != np.uint8
        or array.ndim != 2
        or not 0 < array.size <= PIXELS
        or (shape is not None and array.shape != shape)
    ):
        raise ValueError("Expected a matching H x W uint8 window of 1 to 1048576 pixels")
    if binary:
        if np.any((array != 0) & (array != 255)):
            raise ValueError("Binary masks require 0 or 255")
    elif np.any((array > 2) & (array != 255)):
        raise ValueError("Labels require 0, 1, 2 or 255")


def _pair(labels):
    return (labels == 1).astype(np.uint8) * 255, (labels < 2).astype(np.uint8) * 255


def _tiles(x, y, w, h):
    """Absolute tile corner and matching window/tile slices, all half-open."""
    for top in range(y // TILE * TILE, y + h, TILE):
        y0, y1 = max(top, y), min(top + TILE, y + h)
        for left in range(x // TILE * TILE, x + w, TILE):
            x0, x1 = max(left, x), min(left + TILE, x + w)
            window = np.s_[y0 - y : y1 - y, x0 - x : x1 - x]
            tile = np.s_[y0 - top : y1 - top, x0 - left : x1 - left]
            yield left, top, window, tile


class EditStore:
    """A local database can hold several independent sources, styles and depths."""

    def __init__(self, db_path, identity: dict, width: int, height: int):
        if any(type(n) is not int or n <= 0 or n > 2**31 - 1 for n in (width, height)):
            raise ValueError("Invalid grid dimensions")
        if not isinstance(identity, dict) or not identity:
            raise ValueError("Missing immutable source identity")
        self._entry = identity.get("entry")
        self._dataset_path = identity.get("path")
        self._surface, self._depth = identity.get("surface"), identity.get("depth")
        if self._surface is not None and self._depth is not None:
            if (
                type(self._surface) is not int
                or type(self._depth) is not int
                or not 0 <= self._surface < self._depth
            ):
                raise ValueError("Invalid source layer count or surface index")
        self.path = Path(db_path).resolve()
        self.width, self.height = width, height
        spec = _json({"identity": identity, "width": width, "height": height})
        self.key = hashlib.sha256(spec.encode()).hexdigest()
        with self._transaction(write=True, create=True) as db:
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            if app_id != _APP_ID:
                if app_id or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                    raise ValueError("Expected a separate B22 edit database")
                db.execute(f"PRAGMA application_id={_APP_ID}")
                db.execute("CREATE TABLE sources (source TEXT PRIMARY KEY, spec TEXT NOT NULL)")
                db.execute("""CREATE TABLE revisions (
                    source TEXT, c INTEGER, generation INTEGER NOT NULL,
                    PRIMARY KEY(source,c)) WITHOUT ROWID""")
                db.execute("""CREATE TABLE tiles (
                    source TEXT, c INTEGER, x INTEGER, y INTEGER, data BLOB NOT NULL,
                    crc INTEGER NOT NULL, PRIMARY KEY(source,c,x,y)) WITHOUT ROWID""")
            db.execute("INSERT OR IGNORE INTO sources VALUES (?,?)", (self.key, spec))

    @contextmanager
    def _transaction(self, *, write=False, create=False):
        mode = "rwc" if create else ("rw" if write else "ro")
        with closing(sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True)) as db, db:
            db.execute("PRAGMA cache_size=-2048")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if (
                not create
                and not db.execute("SELECT 1 FROM sources WHERE source=?", (self.key,)).fetchone()
            ):
                raise ValueError("Edit database no longer matches this source")
            yield db

    def _check_depth(self, c):
        if type(c) is not int or abs(c) > 2**31 - 1:
            raise ValueError("Invalid depth")
        if self._surface is not None and self._depth is not None:
            if not 0 <= self._surface + c < self._depth:
                raise ValueError("Depth outside the source CT stack")

    def _validate(self, c, x, y, base):
        self._check_depth(c)
        _check(base)
        h, w = base.shape
        if (
            any(type(n) is not int for n in (x, y))
            or x < 0
            or y < 0
            or x + w > self.width
            or y + h > self.height
        ):
            raise ValueError("Invalid depth or window outside the original grid")

    def _generation(self, db, c):
        row = db.execute(
            "SELECT generation FROM revisions WHERE source=? AND c=?", (self.key, c)
        ).fetchone()
        return row[0] if row else 0

    def _token(self, c, x, y, base, generation):
        # A revision for an equally shaped neighboring crop is still invalid.
        header = _json([self.key, c, x, y, base.shape, generation])
        digest = hashlib.sha256(header.encode())
        digest.update(np.ascontiguousarray(base))
        return digest.hexdigest()

    @staticmethod
    def _tile(db, key):
        row = db.execute(
            "SELECT data,crc FROM tiles WHERE source=? AND c=? AND x=? AND y=?", key
        ).fetchone()
        if not row:
            return None
        raw, crc = row
        if len(raw) != TILE**2 or zlib.crc32(raw) != crc:
            raise ValueError("Damaged edit tile")
        return np.frombuffer(raw, np.uint8).reshape(TILE, TILE)

    def _merge(self, db, c, x, y, base, replacement=None):
        """Read current labels and optionally replace only the intersecting pixels."""
        current = base.copy()
        h, w = base.shape
        for left, top, dst, src in _tiles(x, y, w, h):
            key = self.key, c, left, top
            tile = self._tile(db, key)
            if tile is not None:
                delta = tile[src]
                changed = delta != KEEP
                if np.any(changed & ((base[dst] >= 2) | (delta > 2))):
                    raise ValueError("Edit tile conflicts with the original labels")
                np.copyto(current[dst], delta, where=changed)
            if replacement is None or np.array_equal(current[dst], replacement[dst]):
                continue
            updated = np.full((TILE, TILE), KEEP, np.uint8) if tile is None else tile.copy()
            updated[src] = np.where(replacement[dst] == base[dst], KEEP, replacement[dst])
            if np.any(updated != KEEP):
                raw = updated.tobytes()
                db.execute(
                    "INSERT OR REPLACE INTO tiles VALUES (?,?,?,?,?,?)",
                    (*key, raw, zlib.crc32(raw)),
                )
            else:
                db.execute("DELETE FROM tiles WHERE source=? AND c=? AND x=? AND y=?", key)
        return current

    def read(self, c, x, y, base):
        """Return a fresh class window and an opaque, destination-bound revision."""
        self._validate(c, x, y, base)
        with self._transaction() as db:
            token = self._token(c, x, y, base, self._generation(db, c))
            return self._merge(db, c, x, y, base), token

    def read_pair(self, c, x, y, base):
        labels, revision = self.read(c, x, y, base)
        return *_pair(labels), revision

    def save(self, c, x, y, base, classes, revision):
        """Commit once. Source 2/255 stay fixed. Erasing an editable pixel writes 2."""
        self._validate(c, x, y, base)
        _check(classes, base.shape)
        if np.any((classes == 255) & (base != 255)):
            raise ValueError("Cannot create new outside-papyrus pixels")
        protected = int(np.count_nonzero((base >= 2) & (classes != base)))
        accepted = np.where(base >= 2, base, classes)
        with self._transaction(write=True) as db:
            generation = self._generation(db, c)
            if not isinstance(revision, str) or revision != self._token(c, x, y, base, generation):
                raise StaleEdit(
                    "This view changed or belongs to another window. Reload before saving."
                )
            old = self._merge(db, c, x, y, base, accepted)
            changed = int(np.count_nonzero(old != accepted))
            if changed:
                generation += 1
                db.execute(
                    "INSERT OR REPLACE INTO revisions VALUES (?,?,?)", (self.key, c, generation)
                )
            return {
                "revision": self._token(c, x, y, base, generation),
                "changed": changed,
                "protected": protected,
                "generation": generation,
            }

    def save_pair(self, c, x, y, base, ink, supervision, revision):
        """Restore the 2/255 distinction lost in the native binary pair."""
        self._validate(c, x, y, base)
        _check(ink, base.shape, binary=True)
        _check(supervision, base.shape, binary=True)
        if np.any(ink > supervision):
            raise ValueError("Ink outside supervision mask")
        classes = (ink == 255).astype(np.uint8)
        classes[supervision == 0] = 2
        classes[(supervision == 0) & (base == 255)] = 255
        return self.save(c, x, y, base, classes, revision)

    def export(self, c, base, directory, metadata, *, window=None, revision=None):
        """Write one depth snapshot into a *new* private directory.

        base(x,y,w,h) must return original H x W labels. The reader receives
        full-width strips of no more than 1024**2 pixels. Interactive callers
        supply window=(x,y,w,h) and its revision. Omitting both is the original
        non-interactive request for a snapshot of the latest state.
        Supply the full-grid
        FuenteEtiquetas.par provenance, including any required attribution.
        The JSON sidecar is written last. Return relative filenames.
        """
        self._check_depth(c)
        if self.width > PIXELS or self.width * self.height > NATIVE_LIMIT:
            raise ValueError("Grid exceeds the bounded strip or native mask pixel limit")
        directory = Path(directory)
        with self._transaction() as db:
            # This read and all subsequent tile reads share the very same
            # SQLite snapshot, including while a separate editor is saving.
            generation = self._generation(db, c)
            if window is not None or revision is not None:
                if not isinstance(revision, str) or not isinstance(window, (tuple, list)) or len(window) != 4:
                    raise StaleEdit("A window and its saved revision are required for export.")
                x, y, w, h = window
                if (any(type(v) is not int for v in window) or min(x, y) < 0 or min(w, h) < 1
                        or w * h > PIXELS or x + w > self.width or y + h > self.height):
                    raise ValueError("Invalid export window")
                original = base(x, y, w, h)
                _check(original, (h, w))
                if revision != self._token(c, x, y, original, generation):
                    raise StaleEdit("This view has changed. Reload before export.")
            info = self._export_info(metadata, c, generation)
            entry = info["segmento"]
            keys = ("classes", "inklabels", "supervision_mask")
            names = {k: f"{entry}_{k}.png" for k in keys}
            names["metadata"] = f"{entry}_mascara_corrida.json"
            directory.mkdir(mode=0o700, parents=True, exist_ok=False)
            created = []
            try:
                with ExitStack() as stack:
                    writers = []
                    for k in keys:
                        path = directory / names[k]
                        handle = stack.enter_context(path.open("xb"))
                        created.append(path)
                        png_info = (
                            info
                            if k != "classes"
                            else dict(info, formato_mascara="ink-labels-0-1-2-255")
                        )
                        writers.append(_GreyPNG(handle, self.width, self.height, png_info))
                    step = min(1024, PIXELS // self.width)
                    for y in range(0, self.height, step):
                        h = min(step, self.height - y)
                        original = base(0, y, self.width, h)
                        _check(original, (h, self.width))
                        labels = self._merge(db, c, 0, y, original)
                        for writer, band in zip(writers, (labels, *_pair(labels)), strict=True):
                            writer.rows(band)
                    for writer in writers:
                        writer.finish()
                path = directory / names["metadata"]
                with path.open("x", encoding="utf-8") as handle:
                    created.append(path)
                    handle.write(_json(info) + "\n")
            except BaseException:
                for path in created:
                    path.unlink(missing_ok=True)
                directory.rmdir()
                raise
        return names

    def _export_info(self, metadata, c, generation):
        if not isinstance(metadata, dict):
            raise ValueError("Missing full-grid metadata")
        info = dict(metadata)
        for key in ("segmento", "lamina", "rollo", "base", "run_id"):
            if not isinstance(info.get(key), str) or not info[key]:
                raise ValueError(f"Missing {key} in full-grid metadata")
        entry, sample = info["segmento"], info["rollo"]
        if not re.fullmatch(r"[A-Za-z0-9][\w.-]{0,179}", entry):
            raise ValueError("Invalid ink-label entry name")
        if (
            info["base"] != f"{sample}/segments/{entry}"
            or info["lamina"] != entry
            or info.get("scroll", sample) != sample
            or info.get("recorte") is not None
        ):
            raise ValueError("Expected full-grid ink-label metadata for one entry")
        if self._entry is not None and entry != self._entry:
            raise ValueError("Metadata belongs to another entry")
        if self._dataset_path is not None:
            if info.setdefault("dataset_path", self._dataset_path) != self._dataset_path:
                raise ValueError("Metadata belongs to another dataset path")
        orientation = info.get("orientacion")
        if (
            "cara" not in info
            or not isinstance(orientation, dict)
            or orientation.get("correccion") != [0, 0, 0]
            or any(type(v) is not int for v in orientation["correccion"])
        ):
            raise ValueError("Expected explicit face and native untransformed orientation")
        for key, value in (("ancho", self.width), ("alto", self.height), ("profundidad", c)):
            if key in info and (type(info[key]) is not int or info[key] != value):
                raise ValueError(f"Incorrect full-grid {key}")
            info[key] = value
        info.setdefault("par_id", uuid.uuid4().hex)
        if not isinstance(info["par_id"], str) or not info["par_id"]:
            raise ValueError("Invalid pair ID")
        info["b22"] = {
            **info.get("b22", {}),
            "source": self.key,
            "generation": generation,
            "coordinates": "original entry, zero-based x right, y down, c from surface",
            "change": "local label corrections, source classes 2 and 255 protected",
        }
        if len(_json(info)) > 2**20:
            raise ValueError("Run metadata too large")
        return info


class _GreyPNG:
    """One-pass opaque 8-bit PNG encoder. Each scanline uses filter 0."""

    def __init__(self, stream, width, height, metadata):
        self.stream = stream
        self.encoder = zlib.compressobj(level=4)
        stream.write(b"\x89PNG\r\n\x1a\n")
        self._chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
        # Keyword, no compression, no language tag or translated keyword, UTF-8 text.
        self._chunk(b"iTXt", PNG_META.encode() + b"\0" * 5 + _json(metadata).encode())

    def _chunk(self, kind, data):
        self.stream.write(struct.pack(">I", len(data)))
        self.stream.write(kind)
        self.stream.write(data)
        self.stream.write(struct.pack(">I", zlib.crc32(data, zlib.crc32(kind))))

    def rows(self, band):
        h, w = band.shape
        block = np.empty((h, w + 1), np.uint8)
        block[:, 0] = 0
        block[:, 1:] = band
        data = self.encoder.compress(block)
        if data:
            self._chunk(b"IDAT", data)

    def finish(self):
        self._chunk(b"IDAT", self.encoder.flush())
        self._chunk(b"IEND", b"")
        if self.stream.tell() > NATIVE_LIMIT:
            raise ValueError("PNG exceeds native mask size limit")
