"""Generated-only tests. Run python -B -m unittest -v test_edits in this folder."""

import ast
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import numpy as np
from PIL import Image

if __package__:
    from .edits import PIXELS, PNG_META, EditStore, StaleEdit
else:
    from edits import PIXELS, PNG_META, EditStore, StaleEdit

HERE = Path(__file__).resolve().parent
NATIVE = HERE.parent / "upstream/ink-viewer/src/ink_viewer/server/s3cache_proxy.py"
NATIVE_SHA256 = "734914e0864a6b571be165df0a9eb8a3874f4fe55a8da3f7508000bf53142940"
IDENTITY = {
    "path": "Synthetic/example/paint",
    "style": "A",
    "surface": 10,
    "revision": "generated-v1",
    "label_digest": "synthetic-only",
}
META = {
    "lamina": "paint",
    "segmento": "paint",
    "rollo": "Synthetic",
    "base": "Synthetic/segments/paint",
    "run_id": "inklabels_paint",
    "cara": "unknown",
    "orientacion": {"correccion": [0, 0, 0], "clase": "SIN_CORRECCION"},
    "dataset_path": IDENTITY["path"],
    "credits": "Generated fixture · no human labels",
}


class EditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = self.folder / "sparse edits.db"
        self.h, self.w = 271, 377
        self.store = self.reopen()

    def reopen(self, ident=IDENTITY):
        return EditStore(self.db, ident, self.w, self.h)

    def test_reopen_overlap_tile_edges_erase_repaint_revert(self):
        original = np.zeros((self.h, self.w), np.uint8)
        original[129, 130] = 1
        original.flags.writeable = False
        first = original[121:132, 118:131]
        painted, token = self.store.read(-2, 118, 121, first)
        painted[0, 0], painted[6, 9], painted[-1, -1], painted[-3, -1] = 1, 1, 1, 2
        report = self.store.save(-2, 118, 121, first, painted, token)
        self.assertEqual((report["changed"], report["protected"], report["generation"]), (4, 0, 1))
        expected = original.copy()
        expected[121, 118], expected[127, 127] = 1, 1
        expected[131, 130], expected[129, 130] = 1, 2
        second = original[127:137, 125:175]
        reopened = self.reopen()
        view, token2 = reopened.read(-2, 125, 127, second)
        np.testing.assert_array_equal(view, expected[127:137, 125:175])
        view[2, 5] = 0  # erased pixel came from class 1 and remains editable
        view[8, 30] = 1
        reopened.save(-2, 125, 127, second, view, token2)
        expected[129, 130], expected[135, 155] = 0, 1
        result, token3 = self.reopen().read(-2, 0, 0, original)
        np.testing.assert_array_equal(result, expected)
        self.assertEqual(np.count_nonzero(original), 1)
        self.assertEqual(self.store.save(-2, 0, 0, original, original, token3)["changed"], 5)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM tiles").fetchone()[0], 0)
        self.assertEqual(self.reopen().read(-2, 0, 0, original)[0].tobytes(), original.tobytes())

    def test_native_pair_preserves_ignored_and_outside(self):
        base = np.array([[0, 1, 2, 255, 1]], np.uint8)
        ink, sup, token = self.store.read_pair(0, 120, 34, base)
        np.testing.assert_array_equal(ink, [[0, 255, 0, 0, 255]])
        np.testing.assert_array_equal(sup, [[255, 255, 0, 0, 255]])
        result = self.store.save_pair(0, 120, 34, base, ink, sup, token)
        self.assertEqual(result, {"revision": token, "changed": 0, "protected": 0, "generation": 0})
        ink[0] = [255, 0, 255, 0, 0]
        sup[0] = [255, 255, 255, 255, 0]
        result = self.store.save_pair(0, 120, 34, base, ink, sup, token)
        self.assertEqual((result["changed"], result["protected"]), (3, 2))
        got, t = self.reopen().read(0, 120, 34, base)
        np.testing.assert_array_equal(got, [[1, 0, 2, 255, 2]])
        self.assertEqual(t, result["revision"])
        got[0, 2:4] = 1
        result = self.store.save(0, 120, 34, base, got, t)
        self.assertEqual((result["changed"], result["protected"], result["revision"]), (0, 2, t))

    def test_reject_wrong_destination_stale_and_namespace_leakage(self):
        base = np.zeros((3, 5), np.uint8)
        first, t = self.store.read(0, 12, 15, base)
        first[0, 0] = 1
        for c, x, y, src in [
            (1, 12, 15, base),
            (0, 12, 16, base),
            (0, 11, 15, base),
            (0, 12, 15, base.T),
            (0, 12, 15, first),
        ]:
            with self.subTest(c=c, x=x, y=y), self.assertRaises(StaleEdit):
                self.store.save(c, x, y, src, src, t)
        other = self.reopen()
        alt = self.reopen(dict(IDENTITY, style="B"))
        with self.assertRaises(StaleEdit):
            alt.save(0, 12, 15, base, first, t)
        other.save(0, 12, 15, base, first, t)
        with self.assertRaises(StaleEdit):
            self.store.save(0, 12, 15, base, base, t)
        for store, depth in (
            (alt, 0),
            (other, 1),
            (self.reopen(dict(IDENTITY, surface=11)), 0),
            (self.reopen(dict(IDENTITY, path="Other/example/paint")), 0),
        ):
            np.testing.assert_array_equal(store.read(depth, 12, 15, base)[0], base)

    def test_arbitrary_windows_against_independent_dense_grid(self):
        rng = np.random.default_rng(6127)
        source = rng.choice(np.array([0, 1, 2, 255], np.uint8), (self.h, self.w))
        source.flags.writeable = False
        expected = source.copy()
        for i in range(40):
            h, w = map(int, rng.integers(1, 179, 2))
            x, y = int(rng.integers(self.w - w + 1)), int(rng.integers(self.h - h + 1))
            rect = np.s_[y : y + h, x : x + w]
            base = source[rect]
            opened, revision = self.store.read(-1, x, y, base)
            np.testing.assert_array_equal(opened, expected[rect])
            before = expected.copy()
            for u, v, label in rng.integers(0, 1000, (25, 3)):
                yy, xx = v % h, u % w
                opened[yy, xx] = label % 3
                if source[y + yy, x + xx] in (0, 1):
                    expected[y + yy, x + xx] = label % 3
            report = self.store.save(-1, x, y, base, opened, revision)
            self.assertEqual(report["changed"], np.count_nonzero(before != expected))
            if i % 7 == 0:
                self.store = self.reopen()
        np.testing.assert_array_equal(self.reopen().read(-1, 0, 0, source)[0], expected)

    def test_far_corner_synthetic_window_without_allocating_a_full_grid(self):
        width, height = 11999, 5009
        store = EditStore(self.db, IDENTITY, width, height)
        original = np.zeros((4, 3), np.uint8)
        labels, token = store.read(-7, width - 3, height - 4, original)
        labels[-1, -1] = 1
        store.save(-7, width - 3, height - 4, original, labels, token)
        reopened = EditStore(self.db, IDENTITY, width, height)
        larger = np.zeros((9, 17), np.uint8)
        corner, _ = reopened.read(-7, width - 17, height - 9, larger)
        top, _ = reopened.read(-7, 0, 0, larger)
        np.testing.assert_array_equal(top, larger)
        self.assertEqual(np.argwhere(corner).tolist(), [[8, 16]])
        with self.assertRaises(ValueError):
            reopened.read(-7, width - 16, height - 9, larger)
        with self.assertRaises(ValueError):
            EditStore(self.db, IDENTITY, 9900, 9900).export(
                0, None, self.folder / "too-large", META
            )

    def test_optional_entry_path_and_layer_limits(self):
        store = self.reopen(dict(IDENTITY, surface=10, depth=21, entry="paint"))
        small = np.zeros((1, 1), np.uint8)
        for c in (-10, 10):
            np.testing.assert_array_equal(store.read(c, 0, 0, small)[0], small)
        for c in (-11, 11):
            with self.assertRaisesRegex(ValueError, "outside"):
                store.read(c, 0, 0, small)
            with self.assertRaisesRegex(ValueError, "outside"):
                store.export(c, None, self.folder / "bad", META)
        with self.assertRaisesRegex(ValueError, "another dataset path"):
            store.export(0, None, self.folder / "bad", dict(META, dataset_path="other"))
        with self.assertRaisesRegex(ValueError, "another entry"):
            store.export(
                0,
                None,
                self.folder / "bad",
                dict(META, lamina="other", segmento="other", base="Synthetic/segments/other"),
            )
        with self.assertRaisesRegex(ValueError, "surface"):
            self.reopen(dict(IDENTITY, surface=21, depth=21))

    def test_invalids_cannot_commit(self):
        base = np.zeros((2, 3), np.uint8)
        _, t = self.store.read(0, 0, 0, base)
        for invalid in (base + 17, base + 255, base[:, 0], base[:, :2], base.astype(float)):
            with self.assertRaises(ValueError):
                self.store.save(0, 0, 0, base, invalid, t)
        for ink, sup in ((base + 128, base + 255), (base + 255, base), (base, base.T)):
            with self.assertRaises(ValueError):
                self.store.save_pair(0, 0, 0, base, ink, sup, t)
        for c, x, y in [
            (0, -1, 0),
            (1, self.w - 1, 0),
            (2, 0, self.h - 1),
            (True, 0, 0),
            (0, 2.3, 0),
        ]:
            with self.assertRaises(ValueError):
                self.store.read(c, x, y, base)
        with self.assertRaises(ValueError):
            self.store.read(0, 0, 0, np.zeros((1025, 1024), np.uint8))
        self.assertEqual(self.reopen().read(0, 0, 0, base)[1], t)

    def test_atomic_rollback_if_second_tile_write_fails(self):
        src = np.zeros((2, 3), np.uint8)
        _, t = self.store.read(0, 127, 0, src)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON tiles
                WHEN NEW.x=128 BEGIN SELECT RAISE(ABORT, 'second tile'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "second tile"):
            self.store.save(0, 127, 0, src, src + 1, t)
        opened, revision = self.reopen().read(0, 127, 0, src)
        np.testing.assert_array_equal(opened, src)
        self.assertEqual(t, revision)

    def test_corrupt_tile_rejected(self):
        src = np.zeros((2, 3), np.uint8)
        _, t = self.store.read(0, 127, 0, src)
        self.store.save(0, 127, 0, src, src + 1, t)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE tiles SET data=x'01' WHERE x=128")
        with self.assertRaisesRegex(ValueError, "Damaged"):
            self.reopen().read(0, 127, 0, src)

    def test_export_exact_four_classes_and_native_pair_across_bands(self):
        h, w = 1025, 1061
        grid = np.zeros((h, w), np.uint8)
        grid[::3, ::7], grid[3::7, 5::9], grid[::11, 1::8] = 1, 2, 255
        boundary = PIXELS // w
        rect = np.s_[boundary - 3 : boundary + 4, w - 7 : w]
        grid[rect] = 0
        grid.flags.writeable = False
        expected = grid.copy()
        expected[boundary - 1, w - 1] = 1
        expected[boundary, w - 7] = 2
        expected[boundary + 1, w - 5] = 1
        store = EditStore(self.db, IDENTITY, w, h)
        revision = store.read(4, w - 7, boundary - 3, grid[rect])[1]
        store.save(4, w - 7, boundary - 3, grid[rect], expected[rect], revision)
        calls = []

        def read(x, y, width, height):
            self.assertLessEqual(width * height, PIXELS)
            calls.append((x, y, width, height))
            return grid[y : y + height, x : x + width]

        folder = self.folder / "export"
        files = EditStore(self.db, IDENTITY, w, h).export(4, read, folder, META)
        self.assertEqual(calls, [(0, 0, w, boundary), (0, boundary, w, h - boundary)])
        info = json.loads((folder / files["metadata"]).read_text("utf-8"))
        self.assertEqual((info["ancho"], info["alto"], info["profundidad"]), (w, h, 4))
        self.assertEqual(info["credits"], META["credits"])
        self.assertEqual(info["b22"]["generation"], 1)
        for key, truth in (
            ("classes", expected),
            ("inklabels", (expected == 1) * 255),
            ("supervision_mask", np.isin(expected, (0, 1)) * 255),
        ):
            with Image.open(folder / files[key]) as im:
                self.assertEqual((im.format, im.mode, im.size), ("PNG", "L", (w, h)))
                np.testing.assert_array_equal(np.asarray(im), truth)
                embedded = json.loads(im.info[PNG_META])
                if key == "classes":
                    self.assertEqual(embedded.pop("formato_mascara"), "ink-labels-0-1-2-255")
                self.assertEqual(embedded, info)
        with self.assertRaises(FileExistsError):
            store.export(4, read, folder, META)

    def test_failed_export_does_not_leave_a_partial_pair(self):
        folder = self.folder / "bad"
        for extra in (
            dict(recorte={}),
            dict(profundidad=1),
            dict(lamina="other"),
            dict(orientacion={"correccion": [1, 0, 0]}),
            dict(ancho=self.w - 1),
        ):
            with self.assertRaises(ValueError):
                self.store.export(0, None, folder, dict(META, **extra))
        with self.assertRaises(ValueError):
            self.store.export(0, lambda *a: np.zeros((1, 1), np.uint8), folder, META)
        self.assertFalse(folder.exists())

    @unittest.skipUnless(NATIVE.is_file(), "Requires separate Ink Viewer source checkout")
    def test_export_native_validar_par(self):
        # Isolate the three unchanged pure validators. Importing the complete
        # Unix HTTP server on Windows would also require the fcntl module.
        raw = NATIVE.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(), NATIVE_SHA256,
            "Expected the pinned LF version of s3cache_proxy.py at e2d88f0",
        )
        tree = ast.parse(raw, filename=str(NATIVE))
        defs = {"leer_mascara", "validar_corrida", "validar_par"}
        constants = {"MASK_LIMIT", "MASK_PIXELS", "PNG_META"}
        tree.body = [
            n
            for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in defs)
            or (
                isinstance(n, ast.Assign)
                and isinstance(n.targets[0], ast.Name)
                and n.targets[0].id in constants
            )
        ]
        namespace = {"json": json, "io": io}
        exec(compile(tree, str(NATIVE), "exec"), namespace)
        folder = self.folder / "native"
        grid = np.zeros((self.h, self.w), np.uint8)
        grid[0, :4] = [0, 1, 2, 255]
        files = self.store.export(-3, lambda x, y, w, h: grid[y : y + h, x : x + w], folder, META)
        ink, sup = ((folder / files[k]).read_bytes() for k in ("inklabels", "supervision_mask"))
        info = json.loads((folder / files["metadata"]).read_text("utf-8"))
        validated = namespace["validar_par"](ink, sup, info, "paint", META["base"], -3, "Synthetic")
        self.assertEqual(validated, info)
        with self.assertRaisesRegex(ValueError, "depth"):
            namespace["validar_par"](ink, sup, info, "paint", META["base"], -2, "Synthetic")


if __name__ == "__main__":
    unittest.main()
