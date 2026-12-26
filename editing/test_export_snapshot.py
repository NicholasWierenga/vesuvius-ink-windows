"""Two-editor snapshot regression tests. Small generated grids, no network."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from panel import Panel, StaleEdit


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.state = root / "state"
        self.entry = root / "dataset/Demo/Rev/Tiny"
        zarr = self.entry / "layers.zarr"
        zarr.mkdir(parents=True)
        labels = self.entry / "labels"
        labels.mkdir()
        (root / "dataset/entries.csv").write_text(
            "path,family,sonar_exam\nDemo/Rev/Tiny,synthetic,False\n", encoding="utf-8"
        )
        meta = dict(zarr_format=2, dtype="|u1", order="C", shape=[21, 16, 16],
                    chunks=[21, 16, 16], compressor=None)
        (zarr / ".zarray").write_text(json.dumps(meta))
        (zarr / ".zattrs").write_text(json.dumps(dict(surface_layer_in_this_array=7)))
        (zarr / "0.0.0").write_bytes(bytes(21 * 16 * 16))
        self.base = np.zeros((16, 16), np.uint8)
        self.base[0, :4] = [0, 1, 2, 255]
        for name in ("style_A.png", "origin_label.png"):
            Image.fromarray(self.base).save(labels / name)
        self.reader = Panel(self.entry, self.state)
        self.writer = Panel(self.entry, self.state)
        self.rev, _ = self.reader.window(0, 0, 13)

    def advance(self):
        change = self.base.copy()
        change[0, 0] = 1
        return self.writer.save(0, 0, 13, self.rev, change.tobytes())

    def assert_snapshot(self, result, generation):
        folder = self.state / result["directory"]
        files = result["files"]
        meta = json.loads((folder / files["metadata"]).read_text("utf-8"))
        self.assertEqual(meta["b22"]["generation"], generation)
        expected = self.base.copy()
        expected[0, 0] = generation
        for key, correct in (("classes", expected), ("inklabels", (expected == 1) * 255),
                             ("supervision_mask", (expected < 2) * 255)):
            with Image.open(folder / files[key]) as im:
                np.testing.assert_array_equal(np.array(im), correct)

    def test_writer_before_snapshot_refused_then_explicit_reload(self):
        original = self.reader.store.export

        def before(*args, **kwargs):
            self.assertEqual(self.advance()["changed"], 1)
            return original(*args, **kwargs)

        with patch.object(self.reader.store, "export", before):
            with self.assertRaises(StaleEdit):
                self.reader.export(0, 0, 13, self.rev)
        self.assertFalse((self.state / "exports").exists())
        with self.assertRaises(StaleEdit):
            self.reader.export(0, 0, 13, self.rev)
        self.assertFalse((self.state / "exports").exists())
        reopened = Panel(self.entry, self.state)
        fresh, _ = reopened.window(0, 0, 13)
        self.assert_snapshot(reopened.export(0, 0, 13, fresh), 1)

    def test_writer_after_snapshot_cannot_mix_generations(self):
        # Permit a deterministic writer commit while the reader is open.
        # WAL applies only to this disposable fixture.
        with closing(sqlite3.connect(self.reader.store.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        original = self.reader.store._export_info

        def after(*args, **kwargs):
            self.assertEqual(self.advance()["generation"], 1)
            return original(*args, **kwargs)

        with patch.object(self.reader.store, "_export_info", after):
            result = self.reader.export(0, 0, 13, self.rev)
        self.assert_snapshot(result, 0)
        with self.assertRaises(StaleEdit):
            self.reader.export(0, 0, 13, self.rev)
        fresh, _ = self.reader.window(0, 0, 13)
        self.assert_snapshot(self.reader.export(0, 0, 13, fresh), 1)

    def test_no_missing_misaddressed_or_cross_depth_revision(self):
        for rev in (None, "", "wrong", 1):
            with self.assertRaises(StaleEdit):
                self.reader.export(0, 0, 13, rev)
        with self.assertRaises(StaleEdit):
            self.reader.export(0, 0, 0, self.rev)
        for guard in (dict(window=(0, 0, 16, 16)), dict(revision=self.rev),
                      dict(window=(1, 1, 15, 15), revision=self.rev)):
            with self.assertRaises(StaleEdit):
                self.reader.store.export(13, self.reader.v.labels, self.state / "exports/test",
                                         self.reader.info, **guard)
        self.assertFalse((self.state / "exports").exists())


if __name__ == "__main__":
    unittest.main()
