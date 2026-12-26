"""Generated fixtures only. Run python -B -m unittest viewport.test_reader from the parent."""

import io
import json
import tempfile
import unittest
from pathlib import Path

import numcodecs
import numpy as np
from PIL import Image

from .reader import MIB, Viewport


class ViewportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(self.temp.cleanup)
        self.entry = Path(self.temp.name)
        self.zarr = self.entry / "layers.zarr"
        self.zarr.mkdir()
        self.labels = self.entry / "labels"
        self.labels.mkdir()
        self.attrs = dict(surface_layer_in_this_array=10, layers_from_source=[10, 31],
                          source_layers=41, um_per_px=9.362)
        self.codec = numcodecs.Blosc(cname="zstd", clevel=5, shuffle=2)
        numcodecs.blosc.set_nthreads(1)
        self.meta = dict(zarr_format=2, shape=[21, 296, 303], chunks=[21, 256, 256],
                         dtype="|u1", fill_value=19, order="C", filters=None,
                         dimension_separator=".", compressor=self.codec.get_config())
        self.write_meta()
        y, x = np.ogrid[:296, :303]
        self.style_a = np.array([0, 1, 2, 255], np.uint8)[(2 * y + x) % 4]
        self.origin = np.array([1, 255, 0, 2], np.uint8)[(x + y) % 4]
        Image.fromarray(self.style_a).save(self.labels / "style_A.png")
        Image.fromarray(self.origin).save(self.labels / "origin_label.png")
        plane = ((7 * x + 19 * y) % 239).astype(np.uint8)
        self.layers = plane[None, :, :] + np.arange(21, dtype=np.uint8)[:, None, None]
        self.layers[:, 256:, 256:] = 19
        self.keys = set()
        self.chunk_bytes = 21 * 256 * 256
        for row, col in [(0, 0), (0, 1), (1, 0)]:
            key = f"0.{row}.{col}"
            self.keys.add(key)
            data = np.full((21, 256, 256), 254, dtype=np.uint8)
            tile = self.layers[:, 256 * row:256 * (row + 1), 256 * col:256 * (col + 1)]
            data[:, :tile.shape[1], :tile.shape[2]] = tile
            (self.zarr / key).write_bytes(self.codec.encode(data))

    def write_meta(self):
        (self.zarr / ".zarray").write_text(json.dumps(self.meta), encoding="ascii")
        (self.zarr / ".zattrs").write_text(json.dumps(self.attrs), encoding="ascii")

    def reader(self, **kwargs):
        return Viewport(self.entry, stored=self.keys, **kwargs)

    def test_all_offsets_boundaries_and_cache(self):
        r = self.reader()
        self.assertEqual((r.width, r.height, r.depth, r.surface), (303, 296, 21, 10))
        self.assertEqual((r.source_layers, r.layer_start, r.um_per_px), (41, 10, 9.362))
        for c in range(-10, 11):
            np.testing.assert_array_equal(r.ct(c, 233, 227, 70, 69), self.layers[c+10, 227:, 233:])
        s = r.stats()
        self.assertEqual((s["ct_requests"], s["ct_chunks"], s["ct_hits"], s["ct_fills"]),
                         (21, 3, 60, 21))
        self.assertEqual(s["ct_bytes"], sum((self.zarr / k).stat().st_size for k in self.keys))
        self.assertEqual(s["cached_bytes"], 3 * self.chunk_bytes)
        data = r.ct(0, 0, 0, 303, 296)
        data[:] = 119
        with Image.open(io.BytesIO(r.ct_png(0, 0, 0, 303, 296))) as image:
            np.testing.assert_array_equal(np.asarray(image), self.layers[10])

    def test_second_surface_and_lru(self):
        self.attrs.update(surface_layer_in_this_array=11, layers_from_source=[3, 24],
                          source_layers=28)
        self.write_meta()
        r = self.reader(cache_bytes=self.chunk_bytes * 2)
        for x, y in [(1, 3), (289, 3), (1, 3), (1, 289), (1, 3), (289, 3)]:
            self.assertEqual(r.ct(-11, x, y, 1, 1)[0, 0], self.layers[0, y, x])
            self.assertLessEqual(r.stats()["cached_bytes"], 2 * self.chunk_bytes)
        self.assertEqual(r.stats()["ct_hits"], 2)
        self.assertEqual(r.stats()["ct_chunks"], 4)
        self.assertEqual(r.ct(9, 300, 12, 1, 1)[0, 0], self.layers[20, 12, 300])
        with self.assertRaises(ValueError):
            r.ct(10, 1, 1, 1, 1)

    def test_known_sparse_vs_incomplete_copy(self):
        self.assertEqual(self.reader().ct(-2, 259, 270, 1, 1)[0, 0], 19)
        with self.assertRaises(FileNotFoundError):
            Viewport(self.entry).ct(-2, 259, 270, 1, 1)
        r = self.reader()
        (self.zarr / "0.0.0").unlink()
        with self.assertRaises(FileNotFoundError):
            r.ct(0, 0, 0, 1, 1)
        (self.zarr / "0.1.1").write_bytes(b"unexpected")
        with self.assertRaises(ValueError):
            r.ct(-2, 259, 270, 1, 1)

    def test_labels_round_trip_without_class_coercion(self):
        r = self.reader()
        for get, source in [(r.labels, self.style_a), (r.origin, self.origin)]:
            crop = get(247, 238, 56, 58)
            np.testing.assert_array_equal(crop, source[238:, 247:])
            self.assertEqual(set(np.unique(crop)), {0, 1, 2, 255})
            crop[:] = 99
            np.testing.assert_array_equal(get(0, 0, 303, 296), source)
        self.assertEqual((r.stats()["labels_decodes"], r.stats()["origin_decodes"]), (1, 1))
        self.assertEqual(r.stats()["ct_bytes"], 0)
        self.assertEqual(r.stats()["labels_bytes"], (self.labels / "style_A.png").stat().st_size)

    def test_incompatible_labels(self):
        path = self.labels / "style_B.png"
        for image in (Image.new("RGB", (303, 296)), Image.new("L", (303, 296), 3),
                      Image.new("L", (296, 303))):
            image.save(path)
            with self.assertRaises(ValueError):
                self.reader(style="B").labels(1, 1, 1, 1)

    def test_bounds_checks(self):
        r = self.reader()
        for args in [(0, -1, 0, 1, 1), (0, 0, 0, 304, 1), (0, 0, 1, 23, 296),
                     (0, 0, 0, 0, 1), (0, 0, 0.5, 1, 1), (-11, 0, 0, 1, 1),
                     (11, 0, 0, 1, 1), (False, 0, 0, 1, 1)]:
            with self.assertRaises(ValueError):
                r.ct(*args)
        self.assertEqual(r.stats()["ct_requests"], 0)
        with self.assertRaises(ValueError):
            self.reader(cache_bytes=32 * MIB + 1)
        with self.assertRaises(ValueError):
            Viewport(self.entry, stored={"0.9.9"})

    def test_header_and_block_checks(self):
        key = self.zarr / "0.0.0"
        data = key.read_bytes()
        for raw in (data[:-1], self.codec.encode(b"wrong size"), b"missing"):
            key.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.reader().ct(0, 0, 0, 1, 1)
        for field, value in [("shape", [21, 10000, 10000]), ("chunks", [21, 4096, 4096]),
                             ("shape", [9, 400, 500]), ("dtype", "<u2"),
                             ("compressor", {"id": "unavailable"})]:
            old = self.meta[field]
            self.meta[field] = value
            self.write_meta()
            with self.assertRaises(ValueError):
                self.reader()
            self.meta[field] = old
        self.attrs["surface_layer_in_this_array"] = -1
        self.write_meta()
        with self.assertRaises(ValueError):
            self.reader()

    def test_nominal_large_shape_only_one_local_chunk(self):
        # Generated metadata spans >64 Mi voxels. Materialize one block only.
        self.meta.update(shape=[21, 1801, 2051], compressor=None, dimension_separator="/")
        self.write_meta()
        raw = self.zarr / "0" / "7" / "8"
        raw.parent.mkdir(parents=True)
        raw.write_bytes(bytes([72]) * self.chunk_bytes)
        r = Viewport(self.entry, cache_bytes=0)
        self.assertGreater(np.prod(r.shape), 64 * MIB)
        np.testing.assert_array_equal(r.ct(10, 2048, 1792, 3, 9), np.full((9, 3), 72))
        self.assertEqual((r.stats()["ct_bytes"], r.stats()["cached_bytes"]), (self.chunk_bytes, 0))
        with self.assertRaises(ValueError):
            r.ct(0, 0, 0, 1025, 1)
        with self.assertRaises(ValueError):
            r.labels(0, 0, 1025, 1024)
