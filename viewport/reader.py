"""Exact local windows on the published ink-labels grid.

The source is a single immutable entry, never an HTTP path or a whole volume.
Coordinates are zero-based and half-open. For every (j,i) in the result,
ct(c,x,y,w,h)[j,i] is layers.zarr[surface+c, y+j, x+i]. The dataset's
orientation corrections are already baked in. No scaling, flipping, class
conversion or physical-coordinate inference is performed here.
"""

from __future__ import annotations

import io
import json
import math
import struct
import threading
from collections import OrderedDict
from pathlib import Path

import numcodecs
import numpy as np
from PIL import Image

MIB = 1 << 20
MAX_PLANE = 64 * MIB
MAX_EDGE = 1024
CACHE_CAP = 32 * MIB


class Viewport:
    """Read bounded CT windows and co-registered label windows from a local entry.

    The optional 'stored' collection must come from a complete, independently
    verified inventory of the published chunk keys (relative to layers.zarr).
    Without this list missing files are errors, never inferred blank regions.
    The caller must keep the source immutable for this object's lifetime.

    A lock serializes reads, decoding and LRU updates for one entry. Cache
    limits are per Viewport, so retain only the entries in active use.
    """

    def __init__(self, entry_dir, style="A", *, stored=None, cache_bytes=CACHE_CAP):
        if style not in ("A", "B", "C", "D"):
            raise ValueError("Expected a class label style A, B, C or D")
        if type(cache_bytes) is not int or not 0 <= cache_bytes <= CACHE_CAP:
            raise ValueError("CT cache must be between 0 and 32 MiB")
        self._root = Path(entry_dir).resolve(strict=True)
        self.style = style
        self._lock = threading.Lock()
        self._cache = OrderedDict()
        self._images = {}
        self._counters = dict(
            metadata_bytes=0, ct_requests=0, ct_bytes=0, ct_chunks=0, ct_hits=0, ct_fills=0,
            cache_limit=cache_bytes, cached_bytes=0, labels_bytes=0, origin_bytes=0,
            labels_decodes=0, origin_decodes=0,
        )

        meta = self._metadata(".zarray")
        attrs = self._metadata(".zattrs")
        if (meta.get("zarr_format") != 2 or meta.get("dtype") != "|u1"
                or meta.get("order") != "C" or meta.get("filters")):
            raise ValueError("Expected unfiltered C-order Zarr v2 uint8")
        for field in ("shape", "chunks"):
            v = meta.get(field)
            if (not isinstance(v, list) or len(v) != 3
                    or any(type(n) is not int or n < 1 for n in v) or v[0] != 21):
                raise ValueError(f"Expected {field} [21, height, width]")

        self.shape = tuple(meta["shape"])
        self.depth, self.height, self.width = self.shape
        if self.width * self.height > MAX_PLANE:
            raise ValueError("Source exceeds 64 Mi pixels per reference plane")
        self.chunks = tuple(meta["chunks"])
        _, self._ch, self._cw = self.chunks
        if not (16 <= self._ch <= 256 and 16 <= self._cw <= 256):
            raise ValueError("Expected full-depth blocks with 16–256 pixel sides")
        self._chunk_bytes = self.depth * self._ch * self._cw
        self._sep = meta.get("dimension_separator", ".")
        if self._sep not in (".", "/"):
            raise ValueError("Unsupported Zarr key separator")
        self._fill = meta.get("fill_value")
        if self._fill is not None and (type(self._fill) is not int or not 0 <= self._fill <= 255):
            raise ValueError("Expected uint8 fill value or null")
        self.surface = attrs.get("surface_layer_in_this_array")
        if type(self.surface) is not int or not 0 <= self.surface < self.depth:
            raise ValueError("Missing or invalid surface_layer_in_this_array")
        # Optional render-stack provenance. These are not raw volume indices.
        self.source_layers = attrs.get("source_layers")
        if self.source_layers is not None and (
            type(self.source_layers) is not int or self.source_layers < self.depth
        ):
            raise ValueError("Invalid source layer count")
        indices = attrs.get("layers_from_source")
        self.layer_start = None
        if indices is not None:
            if (not isinstance(indices, list) or len(indices) != 2
                    or any(type(n) is not int or n < 0 for n in indices)
                    or indices[1] - indices[0] != self.depth
                    or (self.source_layers is not None and indices[1] > self.source_layers)):
                raise ValueError("Invalid render-layer interval")
            self.layer_start = indices[0]
        self.um_per_px = attrs.get("um_per_px")
        if self.um_per_px is not None and (
            type(self.um_per_px) not in (int, float)
            or not math.isfinite(self.um_per_px) or self.um_per_px <= 0
        ):
            raise ValueError("Invalid surface-grid pitch")
        self._stored = None if stored is None else frozenset(stored)
        if self._stored is not None:
            for key in self._stored:
                fields = key.split(self._sep)
                if len(fields) != 3 or not all(s.isdecimal() for s in fields):
                    raise ValueError("Expected relative Zarr chunk keys")
                _, row, col = map(int, fields)
                if (key != self._key(row, col) or row * self._ch >= self.height
                        or col * self._cw >= self.width):
                    raise ValueError("Chunk inventory does not match Zarr grid")

        compression = meta.get("compressor")
        self._codec = None
        if compression is not None:
            if not isinstance(compression, dict) or compression.get("id") != "blosc":
                raise ValueError("Expected Blosc-compressed or raw chunks")
            # numcodecs defaults to multiple workers even with OMP_NUM_THREADS=1.
            numcodecs.blosc.set_nthreads(1)
            self._codec = numcodecs.Blosc.from_config(
                {k: v for k, v in compression.items() if k != "id"}
            )

    def _path(self, name):
        path = (self._root / name).resolve()
        if not path.is_relative_to(self._root):
            raise ValueError("Unexpected path outside local entry")
        return path

    @staticmethod
    def _read(path, limit):
        size = path.stat().st_size
        if size > limit:
            raise ValueError(f"Size limit exceeded for {path.name}")
        with path.open("rb") as source:
            data = source.read(size + 1)
        if len(data) != size:
            raise ValueError(f"Source changed while reading {path.name}")
        return data

    def _metadata(self, name):
        data = self._read(self._path("layers.zarr/" + name), MIB)
        self._counters["metadata_bytes"] += len(data)
        meta = json.loads(data)
        if not isinstance(meta, dict):
            raise ValueError(f"Expected object in {name}")
        return meta

    def _window(self, x, y, w, h):
        if (any(type(n) is not int for n in (x, y, w, h))
                or w < 1 or h < 1 or w * h > MAX_EDGE**2
                or x < 0 or y < 0 or x + w > self.width or y + h > self.height):
            raise ValueError("Expected an in-bounds integer (x,y,w,h) with at most 1024² pixels")

    def _key(self, row, col):
        return self._sep.join(("0", str(row), str(col)))

    def _chunk(self, key):
        if key in self._cache:
            self._cache.move_to_end(key)
            self._counters["ct_hits"] += 1
            return self._cache[key]
        path = self._path("layers.zarr/" + key)
        if self._stored is not None and key not in self._stored:
            if path.exists() or self._fill is None:
                raise ValueError(f"Cannot verify fill for unlisted chunk {key}")
            self._counters["ct_fills"] += 1
            return None

        n = self._chunk_bytes
        raw = self._read(path, n + 16)  # Blosc v1 max overhead
        self._counters["ct_bytes"] += len(raw)
        if self._codec is None:
            if len(raw) != n:
                raise ValueError(f"Wrong raw chunk size for {key}")
            data = np.frombuffer(raw, dtype=np.uint8).reshape(self.chunks)
        else:
            if len(raw) < 16:
                raise ValueError(f"Truncated Blosc chunk {key}")
            decoded, _, encoded = struct.unpack_from("<III", raw, 4)
            if decoded != n or encoded != len(raw):
                raise ValueError(f"Unexpected Blosc sizes for {key}")
            data = np.empty(self.chunks, dtype=np.uint8)
            self._codec.decode(raw, out=data)
        self._counters["ct_chunks"] += 1
        budget = self._counters["cache_limit"]
        if n <= budget:
            while self._counters["cached_bytes"] + n > budget:
                _, evicted = self._cache.popitem(last=False)
                self._counters["cached_bytes"] -= evicted.nbytes
            self._cache[key] = data
            self._counters["cached_bytes"] += n
        return data

    def ct(self, c, x, y, w, h):
        """An independent uint8 copy of one window at offset c from the surface."""
        self._window(x, y, w, h)
        if max(w, h) > MAX_EDGE:
            raise ValueError("Expected CT window edges ≤1024 pixels")
        if type(c) is not int or not 0 <= self.surface + c < self.depth:
            raise ValueError("CT depth offset outside stored layers")
        z = self.surface + c
        ch, cw = self._ch, self._cw
        rows = range(y // ch, (y + h - 1) // ch + 1)
        cols = range(x // cw, (x + w - 1) // cw + 1)
        if len(rows) * len(cols) * self._chunk_bytes > 64 * MIB:
            raise ValueError("Decoded CT window exceeds 64 Mi voxels")
        with self._lock:
            self._counters["ct_requests"] += 1
            out = np.empty((h, w), dtype=np.uint8)
            for row in rows:
                by = row * ch
                top, bottom = max(y, by), min(y + h, by + ch)
                for col in cols:
                    bx = col * cw
                    left, right = max(x, bx), min(x + w, bx + cw)
                    dst = out[top - y:bottom - y, left - x:right - x]
                    block = self._chunk(self._key(row, col))
                    if block is None:
                        dst.fill(self._fill)
                    else:
                        dst[:] = block[z, top - by:bottom - by, left - bx:right - bx]
            return out

    def ct_png(self, c, x, y, w, h):
        """Single-channel, exact grayscale PNG without resizing."""
        result = io.BytesIO()
        Image.fromarray(self.ct(c, x, y, w, h)).save(result, format="PNG")
        return result.getvalue()

    def _classes(self, name, filename, x, y, w, h):
        self._window(x, y, w, h)
        with self._lock:
            image = self._images.get(name)
            if image is None:
                # A PNG has no random-access tiles. Decode at most two bounded
                # grayscale planes per entry, once each, never a CT volume.
                raw = self._read(self._path("labels/" + filename), 64 * MIB)
                self._counters[name + "_bytes"] += len(raw)
                with io.BytesIO(raw) as stream:
                    image = Image.open(stream, formats=("PNG",))
                    if (image.size != (self.width, self.height)
                            or image.mode != "L" or image.is_animated):
                        raise ValueError(f"Expected one co-registered grayscale plane: {filename}")
                    image.load()
                    if any(image.histogram()[3:255]):
                        raise ValueError(f"Expected classes 0, 1, 2 and 255 in {filename}")
                self._images[name] = image
                self._counters[name + "_decodes"] += 1
            return np.array(image.crop((x, y, x + w, y + h)), dtype=np.uint8)

    def labels(self, x, y, w, h):
        """Return style A–D classes, preserving both ignore (2) and outside (255)."""
        return self._classes("labels", f"style_{self.style}.png", x, y, w, h)

    def origin(self, x, y, w, h):
        """Return the co-registered origin label unchanged, independent of edits."""
        return self._classes("origin", "origin_label.png", x, y, w, h)

    def stats(self):
        """Snapshot of local payload bytes and cache activity, excluding filesystem overhead."""
        with self._lock:
            return self._counters.copy()
