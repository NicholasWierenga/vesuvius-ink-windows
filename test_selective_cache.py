"""Synthetic cache checks. Never access a reference entry or use a network."""

from copy import deepcopy
import errno
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import selective_cache as storage


KEY = "Example/demo/trial"
PROV = "provenance.json"
STYLE = "labels/style_A.png"
SMALL, LARGE, BLANK = ("layers.zarr/0.0." + str(i) for i in range(3))
FILES = {
    PROV: b"{}", "layers.zarr/.zarray": b"array", "layers.zarr/.zattrs": b"attributes",
    STYLE: b"mask", "labels/origin_label.png": b"other mask",
    SMALL: b"A" * 99_999, LARGE: b"B" * 100_000,
}
PAGES = {"": b"root", "labels": b"labels", "layers.zarr": b"layers"}
INVALID = (ValueError, OSError)


def fixture():
    inventory, rows = {}, []
    for name, data in sorted(FILES.items()):
        size = len(data)
        if name.startswith("labels/") or name == LARGE:
            alg = "sha256"
            oid = hashlib.sha256(data).hexdigest()
            inventory[name] = {"size": size, "lfs": {"oid": oid}}
        else:
            alg = "git-blob-sha1"
            oid = hashlib.sha1(b"blob %d\0" % size + data).hexdigest()
            inventory[name] = {"size": size, "oid": oid}
        rows.append([KEY + "/" + name, size, alg, oid])
    raw = json.dumps(rows, separators=(",", ":")).encode("ascii")
    return inventory, hashlib.sha256(raw).hexdigest()


def no_fetch():
    raise AssertionError("Unexpected fetch")


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory(dir=Path.cwd())))
        self.root = self.home / "cache"
        self.inventory, pin = fixture()
        self.enterContext(patch.dict(storage.PINS, {KEY: pin}))
        self.enterContext(patch.dict(storage.SPECS, {KEY: (256, 768, "test", None, 10)}))

    def cache(self, bind=False):
        obj = storage.Cache(self.root, KEY, storage.REVISION)
        if bind:
            obj.bind(self.inventory)
        return obj

    def test_cold_far_and_restart(self):
        obj = self.cache()
        for suffix, raw in PAGES.items():
            self.assertEqual(obj.page(suffix, lambda: raw), raw)
        self.assertFalse(list(self.root.glob(".catalog*")))
        obj.bind(self.inventory)
        for name in (PROV, STYLE, SMALL):
            self.assertEqual(obj.read(name, self.inventory[name], lambda: FILES[name]), FILES[name])
        self.assertFalse((self.root / LARGE).exists())
        self.assertEqual(obj.stats()["payload_fetches"], 3)
        self.assertEqual(obj.stats()["page_fetches"], 3)
        restart = self.cache()
        for suffix, raw in PAGES.items():
            self.assertEqual(restart.page(suffix, no_fetch), raw)
        restart.bind(self.inventory)
        for name in (SMALL, STYLE):
            self.assertEqual(restart.read(name, self.inventory[name], no_fetch), FILES[name])
        self.assertEqual(restart.read(LARGE, self.inventory[LARGE], lambda: FILES[LARGE]), FILES[LARGE])
        restart.assert_absent(BLANK)
        self.assertFalse((self.root / BLANK).exists())
        counts = restart.stats()
        self.assertEqual(counts["page_hits"], 3)
        self.assertEqual(counts["payload_hits"], 2)
        self.assertEqual(counts["payload_hit_bytes"], len(FILES[SMALL]) + len(FILES[STYLE]))
        self.assertEqual(counts["payload_fetch_bytes"], 100_000)

    def test_scope_and_gate(self):
        for key, rev in ((KEY, "main"), (KEY.upper(), storage.REVISION), ("", "")):
            with self.assertRaises(ValueError):
                storage.Cache(self.root, key, rev)
        self.assertFalse(self.root.exists())
        obj = self.cache()
        with self.assertRaises(ValueError):
            obj.read(SMALL, self.inventory[SMALL], no_fetch)
        with self.assertRaises(ValueError):
            obj.assert_absent(BLANK)
        for suffix in (None, "../", "labels/", "layers.Zarr", "labels/other"):
            with self.assertRaises(ValueError):
                obj.page(suffix, no_fetch)
        for raw in (b"", b"x" * 262_145, bytearray(b"no"), None):
            with self.assertRaises(ValueError):
                obj.page("labels", lambda: raw)

    def test_manifest_substitution_does_not_publish_pages(self):
        obj = self.cache()
        obj.page("", lambda: b"untrusted")
        for name in FILES:
            bad = deepcopy(self.inventory)
            del bad[name]
            with self.assertRaises(ValueError):
                obj.bind(bad)
            bad = deepcopy(self.inventory)
            bad[name]["size"] = True
            with self.assertRaises(ValueError):
                obj.bind(bad)
        for value in ("0" * 40, "x" * 40, False):
            bad = deepcopy(self.inventory)
            bad[SMALL]["oid"] = value
            with self.assertRaises(ValueError):
                obj.bind(bad)
        self.assertFalse(list(self.root.glob(".catalog*")))

    def test_only_bound_immutable_addresses(self):
        obj = self.cache(True)
        for name in (None, BLANK, "layers.zarr/0.0.00", "layers.zarr/0.0.3", "labels/../" + PROV,
                     "../x", "C:\\x", "labels\\style_A.png", "labels/style_A.png:other", "LABELS"):
            with self.assertRaises(ValueError):
                obj.read(name, self.inventory[SMALL], no_fetch)
        self.inventory[STYLE]["lfs"]["oid"] = "0" * 64
        with self.assertRaises(ValueError):
            obj.read(STYLE, self.inventory[STYLE], no_fetch)
        with self.assertRaises(ValueError):
            obj.assert_absent(SMALL)
        with self.assertRaises(ValueError):
            obj.bind(self.inventory)

    def test_bad_miss_or_missing_stored_never_fills(self):
        obj = self.cache(True)
        for name, data in FILES.items():
            for raw in (data[:-1], data + b"!", b"!" + data[1:], bytearray(data)):
                with self.assertRaises(ValueError):
                    obj.read(name, self.inventory[name], lambda: raw)
                self.assertFalse((self.root / name).exists())
            with self.assertRaises(FileNotFoundError):
                obj.read(name, self.inventory[name], lambda: (_ for _ in ()).throw(FileNotFoundError()))
        self.assertEqual(obj.stats()["payload_fetches"], 0)

    def test_corrupt_hits_never_heal(self):
        obj = self.cache(True)
        for name in (PROV, STYLE, SMALL, LARGE):
            dest = self.root / name
            data = FILES[name]
            obj.read(name, self.inventory[name], lambda: data)
            for raw in (data[:-1], data + b"!", b"!" + data[1:]):
                dest.write_bytes(raw)
                with self.assertRaises(INVALID):
                    obj.read(name, self.inventory[name], no_fetch)
                self.assertEqual(dest.read_bytes(), raw)
            dest.write_bytes(data)
        (self.root / STYLE).write_bytes(b"x")
        with self.assertRaises(INVALID):
            self.cache(True)

    def test_restart_defers_inactive_chunk_hash_until_access(self):
        obj = self.cache(True)
        for name in (SMALL, LARGE):
            obj.read(name, self.inventory[name], lambda: FILES[name])
        (self.root / LARGE).write_bytes(b"X" * len(FILES[LARGE]))
        with patch.object(storage, "_digest", wraps=storage._digest) as digest:
            again = self.cache(True)
            self.assertEqual(digest.call_count, 0)
            self.assertEqual(again.read(SMALL, self.inventory[SMALL], no_fetch), FILES[SMALL])
            self.assertEqual(digest.call_count, 1)
            with self.assertRaises(ValueError):
                again.read(LARGE, self.inventory[LARGE], no_fetch)
            self.assertEqual(digest.call_count, 2)
            self.assertEqual(again.stats()["payload_hit_bytes"], len(FILES[SMALL]))

    def test_cached_page_size_bound(self):
        obj = self.cache()
        raw = b"x" * 262_144
        obj.page("", lambda: raw)
        obj.bind(self.inventory)
        self.assertEqual(self.cache().page("", no_fetch), raw)
        (self.root / ".catalog.json").write_bytes(raw + b"!")
        with self.assertRaises(INVALID):
            self.cache()

    def test_unknown_layout_and_fill_injection(self):
        obj = self.cache(True)
        for name in ("extra", "labels/style_B.png", "layers.zarr/0.00.0", "layers.zarr/0.0.3", BLANK):
            path = self.root / name
            path.write_bytes(b"x")
            with self.assertRaises(INVALID):
                self.cache(True)
            if name == BLANK:
                with self.assertRaises(INVALID):
                    obj.assert_absent(BLANK)
            path.unlink()
        (self.root / PROV).mkdir()
        with self.assertRaises(INVALID):
            self.cache(True)

    def test_foreign_directory_or_cache(self):
        self.root.mkdir()
        other = self.root / "other"
        other.write_bytes(b"existing")
        with self.assertRaises(INVALID):
            self.cache()
        self.assertEqual(list(self.root.iterdir()), [other])
        other.unlink()
        self.cache()
        (self.root / ".b39-cache").write_bytes(b"foreign")
        with self.assertRaises(INVALID):
            self.cache()

    def test_incomplete_marked_cache_not_repaired(self):
        self.cache()
        folder = self.root / "layers.zarr"
        folder.rmdir()
        with self.assertRaises(INVALID):
            self.cache()
        self.assertFalse(folder.exists())

    def test_layout_mutation_in_session(self):
        obj = self.cache(True)
        path = self.root / "layers.zarr/other"
        path.write_bytes(b"unexpected")
        with self.assertRaises(INVALID):
            obj.read(SMALL, self.inventory[SMALL], no_fetch)
        path.unlink()
        obj.read(SMALL, self.inventory[SMALL], lambda: FILES[SMALL])
        (self.root / SMALL).unlink()
        with self.assertRaises(INVALID):
            obj.read(SMALL, self.inventory[SMALL], no_fetch)

    def test_directory_swap_during_fetch(self):
        obj = self.cache(True)
        old = self.home / "prior"
        labels = self.root / "labels"

        def changed():
            labels.rename(old)
            labels.mkdir()
            return FILES[STYLE]

        with self.assertRaises(INVALID):
            obj.read(STYLE, self.inventory[STYLE], changed)
        self.assertEqual(list(old.iterdir()), [])
        self.assertEqual(list(labels.iterdir()), [])

    def test_hardlink_at_file_or_page(self):
        obj = self.cache(True)
        outside = self.home / "other"
        outside.write_bytes(FILES[PROV])
        for name in (PROV, ".catalog.json"):
            dest = self.root / name
            os.link(outside, dest)
            with self.assertRaises(INVALID):
                storage.checked_file(dest)
            with self.assertRaises(INVALID):
                self.cache()
            if name == PROV:
                with self.assertRaises(INVALID):
                    obj.read(PROV, self.inventory[PROV], no_fetch)
            dest.unlink()
        self.assertEqual(outside.read_bytes(), FILES[PROV])

    def test_linked_ancestor_and_replaced_subfolder(self):
        def link(src, dst):
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(src), str(dst))
                self.addCleanup(dst.rmdir)
            else:
                dst.symlink_to(src, target_is_directory=True)
                self.addCleanup(dst.unlink)

        outside = self.home / "outside"
        outside.mkdir()
        ancestor = self.home / "linked"
        link(outside, ancestor)
        with self.assertRaises(INVALID):
            storage.checked_dir(ancestor / "cache", create=True)
        obj = self.cache(True)
        labels = self.root / "labels"
        labels.rmdir()
        link(outside, labels)
        with self.assertRaises(INVALID):
            obj.read(STYLE, self.inventory[STYLE], no_fetch)
        self.assertEqual(list(outside.iterdir()), [])

    def test_paths(self):
        missing = self.home / "pending"
        self.assertEqual(storage.checked_dir(missing, missing_ok=True), missing)
        self.assertFalse(missing.exists())
        for path in (Path("local"), self.home / ".." / "alias", missing / "child"):
            with self.assertRaises(INVALID):
                storage.checked_dir(path, missing_ok=True)
        if os.name == "nt":
            self.root.mkdir()
            for path in ("x:stream", "NUL.txt", "aux", "dot.", "space ", "CACHE"):
                with self.assertRaises(INVALID):
                    storage.checked_dir(self.home / path, missing_ok=True)
            with self.assertRaises(INVALID):
                storage.checked_dir(Path(r"\\server\share\cache"), missing_ok=True)

    def test_interruption_never_exposes_final_object(self):
        obj = self.cache(True)
        with patch.object(storage.os, "fsync", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                obj.read(PROV, self.inventory[PROV], lambda: FILES[PROV])
        self.assertFalse((self.root / PROV).exists())
        with self.assertRaises(INVALID):
            self.cache()

    def test_linux_rename_diagnostic_is_specific(self):
        with (patch.object(storage, "sys") as system, patch.object(storage, "ctypes") as abi,
              patch.object(storage, "os", wraps=os) as files):
            system.platform, files.name = "linux", "posix"
            rename = abi.CDLL.return_value.renameat2
            rename.return_value = -1
            abi.get_errno.return_value = errno.EINVAL
            with self.assertRaisesRegex(storage.CacheRenameError, "Linux filesystem.*Windows Python") as error:
                storage._rename_exclusive("part", "target", 9)
            self.assertEqual(error.exception.errno, errno.EINVAL)
            rename.assert_called_once_with(9, b"part", 9, b"target", 1)
            for code in (errno.EEXIST, errno.EACCES, errno.EIO):
                abi.get_errno.return_value = code
                with self.assertRaises(OSError) as failure:
                    storage._rename_exclusive("part", "target", 9)
                self.assertEqual(failure.exception.errno, code)
            files.rename.assert_not_called()
            files.replace.assert_not_called()
            files.link.assert_not_called()
            files.unlink.assert_not_called()

    def test_publication_collision_and_interruption_preserve_files(self):
        # Exercise publication directly, even on a mount unable to initialize a cache.
        dest = self.home / "existing"
        dest.write_bytes(b"foreign")
        original = dest.stat()
        with storage._guard(self.home) as directory:
            with self.assertRaises(FileExistsError):
                directory.publish("existing", b"competing")
            with (patch.object(storage, "_rename_exclusive", side_effect=InterruptedError),
                  self.assertRaises(InterruptedError)):
                directory.publish("absent", b"interrupted")
        self.assertEqual(dest.read_bytes(), b"foreign")
        self.assertTrue(os.path.samestat(original, dest.stat()))
        self.assertFalse((self.home / "absent").exists())
        self.assertCountEqual([p.read_bytes() for p in self.home.glob(".part-*")],
                              [b"competing", b"interrupted"])

    def test_competing_target_not_overwritten(self):
        obj = self.cache(True)
        dest = self.root / PROV
        rename = storage._rename_exclusive

        def contender(*args):
            with dest.open("xb") as stream:
                stream.write(b"existing")
            rename(*args)

        with patch.object(storage, "_rename_exclusive", contender), self.assertRaises(OSError):
            obj.read(PROV, self.inventory[PROV], lambda: FILES[PROV])
        self.assertEqual(dest.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
