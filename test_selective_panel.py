"""Generated-only CLI, localhost protocol and cross-mode state checks."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
import gzip
from http.client import HTTPConnection
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import selective_panel as app
import full_source
import panel
from test_selective_source import InventedSource
import test_full_source as fixture
import numcodecs
import numpy as np
from PIL import Image


KEY = fixture.NAME
SIDE = 512
N = SIDE * SIDE


def _png(plane):
    out = io.BytesIO()
    Image.fromarray(plane).save(out, format="PNG")
    return out.getvalue()


def _generated():
    """Replace the Ink Windows test markers with valid PNGs and sparse Blosc CT."""
    files = fixture.fixture()
    style = np.tile(np.array([0, 1, 2, 255], "u1"), (512, 192))
    files[fixture.STYLE] = _png(style)
    files[fixture.ORIGIN] = _png(np.roll(style, 1, axis=1))
    codec = numcodecs.Blosc(cname="zstd", clevel=5, shuffle=2)
    numcodecs.blosc.set_nthreads(1)
    for i, path in enumerate(sorted(files)):
        if path.startswith("layers.zarr/0."):
            files[path] = codec.encode(np.full((21, 256, 256), 5 + i, "u1"))
    return files, style


@contextmanager
def _local_server(view):
    with panel.server_for(view) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(3)


class Arguments(unittest.TestCase):
    def test_explicit_modes_and_fixed_entry(self):
        self.assertEqual(len(app.PINS), 8)
        parse = app.parser().parse_args
        base = ["--state", "edits", "--cache", "cache", "--entry"]
        for key in app.PINS:
            self.assertTrue(parse([*base, key, "--remote"]).remote)
            self.assertFalse(parse([*base, key, "--cached"]).remote)
        key = next(iter(app.PINS))
        for tail in ([key], [key, "--remote", "--cached"], [key, "--rem"],
                     [key, "--remote", "--url", "example.invalid"],
                     [key, "--remote", "--revision", "main"],
                     ["../" + key, "--remote"], [key + "/", "--cached"]):
            with self.subTest(tail=tail), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse([*base, *tail])


class StateSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory(dir=Path(__file__).resolve().parent)))
        self.state, self.cache = self.tmp / "state", self.tmp / "cache"
        self.key = next(iter(app.PINS))
        self.source = self.enterContext(patch.object(app, "open_source"))

    def reject(self, cache, state, **kwargs):
        with self.assertRaises((ValueError, OSError)):
            app.SelectivePanel(self.key, cache, state, **kwargs)
        self.source.assert_not_called()

    def test_root_aliases_and_dedicated_state(self):
        self.cache.mkdir()
        self.state.mkdir()
        for cache, state in ((self.cache, self.cache), (self.cache, self.cache / "edits"),
                             (self.state / "cache", self.state), (self.cache, self.cache / ".."),
                             (self.cache, panel.ROOT / "upstream"), (self.cache, self.tmp / "missing" / "leaf")):
            self.reject(cache, state, remote=True)
        self.reject(self.cache, self.state, remote=1)
        (self.state / "unrelated.txt").write_bytes(b"unchanged")
        self.reject(self.cache, self.state, remote=True)

    def test_hard_links_and_redirection(self):
        self.state.mkdir()
        outside = self.tmp / "outside"
        outside.write_bytes(b"unchanged")
        for name in ("edits.sqlite3", "edits.sqlite3-journal", "edits.sqlite3-wal",
                     "edits.sqlite3-shm", "exports"):
            alias = self.state / name
            alias.hardlink_to(outside)
            self.reject(self.cache, self.state, remote=True)
            alias.unlink()
        self.assertEqual(outside.read_bytes(), b"unchanged")

    def test_incomplete_or_unrelated_state_is_read_only(self):
        for i, (name, raw) in enumerate([
            ("edits.sqlite3", b""), ("edits.sqlite3", bytes(100)),
            ("edits.sqlite3-journal", b"prior"), ("edits.sqlite3-wal", b"prior"),
            ("edits.sqlite3-shm", b"prior"),
        ]):
            folder = self.tmp / f"state-{i}"
            folder.mkdir()
            (folder / name).write_bytes(raw)
            self.reject(self.cache, folder, remote=True)
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, {name: raw})
        (self.state / "exports").mkdir(parents=True)
        self.reject(self.cache, self.state, remote=True)
        self.assertFalse((self.state / "edits.sqlite3").exists())

    def test_unverified_source_creates_no_edits(self):
        self.source.side_effect = ValueError("unverified")
        with self.assertRaisesRegex(ValueError, "unverified"):
            app.SelectivePanel(self.key, self.cache, self.state, remote=False)
        self.assertFalse(self.state.exists())


class Operator(unittest.TestCase):
    def setUp(self):
        files, self.style = _generated()
        pin = fixture.digest(fixture.rows(files))
        self.enterContext(patch.dict(full_source.PINS, {KEY: pin}, clear=True))
        self.enterContext(patch.dict(full_source.SPECS, {KEY: fixture.SPEC}, clear=True))
        self.tmp = Path(self.enterContext(TemporaryDirectory(dir=Path(__file__).resolve().parent)))
        self.state, self.cache = self.tmp / "state", self.tmp / "cache"
        self.root = self.tmp / "generated" / KEY
        for name, data in files.items():
            dest = self.root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        # Both launchers use their original readers. Only upstream replies are invented.
        self.enterContext(patch("selective_transport._connect", side_effect=AssertionError("Network")))
        self.site = InventedSource(files)
        self.view = app.SelectivePanel(KEY, self.cache, self.state, remote=True, transport=self.site)
        self.assertCountEqual(self.site.reads, [fixture.PROV, fixture.ATTRS, fixture.ARRAY,
                                               fixture.STYLE, fixture.ORIGIN])
        self.full = panel.Panel(self.root, self.tmp / "full", full_revision=full_source.REVISION)

    def _request(self, path, status=200, body=None, **headers):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET" if body is None else "POST", path, body=body, headers=headers)
            reply = conn.getresponse()
            payload = reply.read()
            self.assertEqual(reply.status, status)
            self.assertEqual(reply.getheader("Cache-Control"), "no-store")
            if reply.getheader("Content-Encoding") == "gzip":
                return reply.getheader("X-Revision"), gzip.decompress(payload)
            return json.loads(payload)
        finally:
            conn.close()

    def test_original_identity_and_disclosure(self):
        self.assertEqual(self.view.info, self.full.info)
        self.assertEqual(self.view.store.key, self.full.store.key)
        self.assertEqual(self.view.window(0, 0, 0), self.full.window(0, 0, 0))
        cached = app.SelectivePanel(KEY, self.cache, self.state, remote=False)
        self.assertIn("Offline cache", cached.config()["credit"])
        self.assertFalse(cached.config()["remote"])
        self.assertEqual(cached.info, self.full.info)
        self.assertEqual(cached.window(0, 0, 0), self.full.window(0, 0, 0))
        with self.assertRaises(FileNotFoundError):
            cached.window(256, 0, 0)
        counts = cached.v.stats()["access"]
        self.assertEqual((counts["page_fetches"], counts["payload_fetches"]), (0, 0))

    def test_modes_reach_the_stock_launcher_boundary(self):
        options = ["--entry", KEY, "--cache", str(self.cache), "--state", str(self.state)]
        for mode in ("--remote", "--cached"):
            with (patch("selective_source.PinnedHF", return_value=self.site) as transport,
                  patch.object(panel, "server_for") as factory,
                  redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err):
                server = factory.return_value.__enter__.return_value
                server.server_port = 12345
                server.serve_forever.side_effect = KeyboardInterrupt
                app.main([*options, mode])
                self.assertEqual(out.getvalue().strip(), "http://127.0.0.1:12345/")
                self.assertIn("Edits stay local", err.getvalue())
                self.assertEqual(factory.call_args.args[0].remote, mode == "--remote")
                self.assertEqual(transport.call_count, int(mode == "--remote"))
        with (patch.object(panel, "CORE_HASH", "invalid"), patch.object(app, "open_source") as acquire,
              redirect_stderr(io.StringIO()), self.assertRaises(SystemExit)):
            app.main([*options, "--remote"])
        acquire.assert_not_called()

    def test_never_recovers_or_removes_sidecars_on_its_own(self):
        db = self.state / "edits.sqlite3"
        before = db.read_bytes()
        for extra in ("-journal", "-shm", "-wal"):
            sidecar = db.with_name(db.name + extra)
            sidecar.write_bytes(b"pending")
            with self.assertRaises(ValueError):
                app.SelectivePanel(KEY, self.cache, self.state, remote=False)
            with self.assertRaises(ValueError):
                self.view.window(0, 0, 0)
            self.assertEqual(sidecar.read_bytes(), b"pending")
            self.assertEqual(db.read_bytes(), before)
            sidecar.unlink()
        self.view.window(0, 0, 0)

    def test_database_replaced_in_place(self):
        db = self.state / "edits.sqlite3"
        original = db.rename(self.tmp / "prior")
        db.write_bytes(original.read_bytes())
        with self.assertRaisesRegex(ValueError, "path changed"):
            self.view.window(0, 0, 0)

    def test_live_hardlink_rejected_before_sqlite(self):
        token, data = self.view.window(0, 0, 0)
        outside = self.tmp / "outside"
        outside.hardlink_to(self.state / "edits.sqlite3")
        before = outside.read_bytes()
        with self.assertRaises((OSError, ValueError)):
            self.view.save(0, 0, 0, token, data[-N:])
        self.assertEqual(outside.read_bytes(), before)

    def test_replaced_state_root_rejected_before_sqlite(self):
        prior = self.state.rename(self.tmp / "old")
        self.state.mkdir()
        copy = (prior / "edits.sqlite3").read_bytes()
        (self.state / "edits.sqlite3").write_bytes(copy)
        with self.assertRaisesRegex(ValueError, "path changed"):
            self.view.window(0, 0, 0)

    def test_protocol_faults_edit_and_export(self):
        self.port = self.enterContext(_local_server(self.view))
        self._request("/config", 403, Host="example.invalid")
        self._request("/config", 403, Origin="http://example.invalid")
        cfg = self._request("/config")
        self.assertTrue(cfg["remote"])
        self.assertIn("Hugging Face", cfg["credit"])
        self.assertEqual(cfg["start"], [0, 0])
        self._request("/marks", 403)
        auth = {"X-Panel": cfg["token"]}
        self.assertEqual(self._request("/marks", **auth), self.full.marks())
        self.assertEqual(self.view.v.stats()["ct_requests"], 0)
        self._request("/window?x=257&y=0&c=0", 422, **auth)
        self._request("/window?x=0&y=0&c=10", 422, **auth)
        self.assertEqual(self._request("/window?x=0&y=0&c=0", **auth), self.full.window(0, 0, 0))
        far = "?x=256&y=0&c=0"
        name = "layers.zarr/0.1.2"
        missing = self.site.files.pop(name)
        try:
            self.assertIn("No fill", self._request("/window" + far, 422, **auth)["error"])
            self.assertFalse((self.cache / name).exists())
        finally:
            self.site.files[name] = missing
        rev, data = self._request("/window" + far, **auth)
        self.assertEqual((rev, data), self.full.window(256, 0, 0))
        self.assertEqual(self.site.reads[5:], [fixture.SMALL, fixture.LARGE, name, name])
        reads = self.site.reads.copy()
        change = bytearray(data[-N:])
        change[0], change[2], change[3] = 1, 0, 0
        post = {**auth, "X-Revision": rev}
        self._request("/save" + far, 400, b"short", **post)
        saved = self._request("/save" + far, 200, change, **post)
        self.assertEqual((saved["changed"], saved["protected"]), (1, 2))
        self._request("/save" + far, 409, change, **post)
        self._request("/export" + far, 409, b"", **post)
        self.assertFalse((self.state / "exports").exists())
        post["X-Revision"] = saved["revision"]
        out = self._request("/export" + far, 200, b"", **post)
        self.assertEqual(self.view.v.stats()["ct_requests"], 3)
        self.assertEqual(self.site.reads, reads)
        folder = self.state / out["directory"]
        files = out["files"]
        meta = json.loads((folder / files["metadata"]).read_bytes())
        self.assertEqual(meta["source_grid"], self.full.info["source_grid"])
        self.assertEqual(meta["attribution"], self.full.credit)
        self.assertEqual(meta["b22"]["source"], self.full.store.key)
        expected = self.style.copy()
        expected[0, 256] = 1
        for role, plane in (("classes", expected), ("inklabels", (expected == 1) * 255),
                            ("supervision_mask", (expected < 2) * 255)):
            with Image.open(folder / files[role]) as image:
                np.testing.assert_array_equal(np.asarray(image), plane)
        # Reopen the selective edits with the unchanged full-source launcher.
        original = panel.Panel(self.root, self.state, full_revision=full_source.REVISION)
        self.assertEqual(original.window(256, 0, 0)[1][-N:], expected[:, 256:].tobytes())
        self.assertEqual(original.window(256, 0, 1)[1][-N:], self.style[:, 256:].tobytes())


if __name__ == "__main__":
    unittest.main()
