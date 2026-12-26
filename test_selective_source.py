"""End-to-end dry checks. No network, real input, editor assets or credentials."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import numcodecs
from PIL import Image

import full_source
import test_full_source as sample
from test_selective_catalog import _listings
from selective_panel import SelectivePanel


class InventedSource:
    def __init__(self, files):
        self.pages = _listings(files)
        self.files = files.copy()
        self.reads = []

    def page(self, key, suffix):
        if key != sample.NAME:
            raise ValueError("Outside test input")
        return self.pages[suffix]

    def read(self, key, name, info):
        if key != sample.NAME:
            raise ValueError("Outside test input")
        self.reads.append(name)
        if name not in self.files:
            raise FileNotFoundError(name)
        return self.files[name]


class OnDemand(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.cache, self.state = self.root / "cache", self.root / "state"
        self.enterContext(patch("selective_transport._connect", side_effect=AssertionError("Network")))
        self.enterContext(patch.dict(full_source.SPECS, {sample.NAME: sample.SPEC}, clear=True))
        self.enterContext(patch.dict(full_source.PINS, {}, clear=True))
        files = sample.fixture()
        for name, value in ((sample.STYLE, 0), (sample.ORIGIN, 1)):
            buf = io.BytesIO()
            Image.new("L", (768, 512), value).save(buf, "PNG")
            files[name] = buf.getvalue()
        numcodecs.blosc.set_nthreads(1)
        codec = numcodecs.Blosc(cname="zstd", clevel=5, shuffle=2)
        for n, key in enumerate([sample.SMALL, sample.LARGE, "layers.zarr/0.1.2"]):
            block = np.full((21, 256, 256), 10 + n, dtype=np.uint8)
            block[:, 5, 6] = np.arange(21)
            if key == sample.LARGE:
                block[:3] = np.random.default_rng(7).integers(
                    0, 256, size=(3, 256, 256), dtype=np.uint8)
            files[key] = bytes(codec.encode(block))
        self.pin(files)

    def pin(self, files):
        self.site = InventedSource(files)
        full_source.PINS[sample.NAME] = sample.digest(sample.rows(files))

    def open(self, remote=True):
        return SelectivePanel(sample.NAME, self.cache, self.state,
                              remote=remote, transport=self.site if remote else None)

    def test_offline_open_never_initializes_an_empty_cache(self):
        with self.assertRaises(FileNotFoundError):
            self.open(False)
        self.assertFalse(self.cache.exists())
        self.cache.mkdir()
        with self.assertRaises(FileNotFoundError):
            self.open(False)
        self.assertEqual(list(self.cache.iterdir()), [])
        self.assertFalse(self.state.exists())
        self.assertEqual(self.site.reads, [])

    def test_cold_reopen_and_unannounced_edge(self):
        p = self.open()
        self.assertEqual(set(self.site.reads), full_source._HEADERS | {sample.STYLE, sample.ORIGIN})
        self.assertEqual(p.marks(), [[512 * 512, 256 * 512]])
        rev, planes = p.window(0, 0, 0)
        self.assertEqual(len(self.site.reads), 7)
        a = np.frombuffer(planes, np.uint8).reshape(4, 512, 512)
        self.assertEqual(a[:, 0, 0].tolist(), [10, 0, 1, 0])
        self.assertTrue((a[0, 256:] == 0).all())
        self.assertEqual(a[0, 5, 6], 11)
        labels = a[3].copy()
        labels[15, 270] = 1
        result = p.save(0, 0, 0, rev, labels.tobytes())
        self.assertEqual(result["changed"], 1)
        p.export(0, 0, 0, result["revision"])
        self.assertEqual(len(self.site.reads), 7)
        q = self.open(False)
        self.assertEqual(q.window(0, 0, 0)[1][3*512*512 + 15*512 + 270], 1)
        with self.assertRaises(FileNotFoundError):
            q.window(256, 0, 0)
        r = self.open()
        data = r.window(256, 0, 0)[1]
        self.assertEqual(data[511*512+511], 12)
        self.assertEqual(data[3*512*512 + 15*512 + 14], 1)
        self.assertEqual(len(self.site.reads), 8)
        self.assertEqual(self.open(False).window(256, 0, 0)[1], data)

    def test_no_fill_or_cache_publication_on_failure(self):
        p = self.open()
        b = self.site.files.pop(sample.SMALL)
        with self.assertRaises(FileNotFoundError):
            p.window(0, 0, 0)
        for bad in [b[:-1], b + b"x", b"x" * len(b)]:
            self.site.files[sample.SMALL] = bad
            with self.assertRaises(ValueError):
                p.window(0, 0, 0)
            self.assertFalse((self.cache / sample.SMALL).exists())
        self.site.files[sample.SMALL] = b
        p.window(0, 0, 0)
        (self.cache / sample.SMALL).write_bytes(b"x" * len(b))
        before = self.site.reads[:]
        with self.assertRaises(ValueError):
            self.open().window(0, 0, 0)
        self.assertEqual(self.site.reads, before)

    def test_reject_spurious_gap_payload_before_fill(self):
        p = self.open()
        (self.cache / sample.ABSENT).write_bytes(b"x")
        with self.assertRaises(ValueError):
            p.window(0, 0, 0)
        with self.assertRaises(ValueError):
            self.open()

    def test_authenticated_header_contract_before_images(self):
        files = self.site.files
        obj = json.loads(files[sample.PROV])
        files[sample.PROV] = sample.encode(dict(obj, sonar_exam_region=True))
        self.pin(files)
        with self.assertRaises(ValueError):
            self.open()
        self.assertFalse(self.state.exists())
        self.assertEqual(set(self.site.reads), full_source._HEADERS)

    def test_bad_catalog_never_reaches_files(self):
        self.site.pages["layers.zarr"] = b"[]"
        with self.assertRaises(ValueError):
            self.open()
        self.assertEqual(self.site.reads, [])
        self.assertFalse(self.state.exists())
        self.assertFalse(list(self.cache.glob(".catalog*")))


if __name__ == "__main__":
    unittest.main()
