"""Offline catalog tests using only Ink Windows's generated full-entry fixture."""

import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import selective_catalog as catalog
import test_full_source as sample


def _git(kind, body):
    return hashlib.sha1(kind + b" %d\0" % len(body) + body).hexdigest()


def _listings(files):
    """Simulate HF tree responses independently from the reader."""
    pages = {"": [], "labels": [], "layers.zarr": []}
    extra = {name: b"aux" for name in (
        "preview.jpg", "labels/reasons.png", "labels/style_B.png",
        "labels/style_C.png", "labels/style_D.png", "labels/style_E.tif",
    )}
    for path, content in {**files, **extra}.items():
        size = len(content)
        row = dict(type="file", path=sample.NAME + "/" + path, size=size)
        if path.endswith((".png", ".jpg", ".tif")) or size >= 100_000:
            oid = hashlib.sha256(content).hexdigest()
            content = (b"version https://git-lfs.github.com/spec/v1\noid sha256:%s\nsize %d\n"
                       % (oid.encode(), size))
            row.update(lfs=dict(oid=oid, size=size, pointerSize=len(content)), xetHash="a" * 64)
        row["oid"] = _git(b"blob", content)
        folder, slash, _ = path.partition("/")
        pages[folder if slash else ""].append(row)

    for name in ("labels", "layers.zarr"):
        data = b"".join(
            b"100644 %s\0" % row["path"].rsplit("/", 1)[1].encode() + bytes.fromhex(row["oid"])
            for row in sorted(pages[name], key=lambda item: item["path"])
        )
        pages[""].append(dict(type="directory", path=sample.NAME + "/" + name,
                              oid=_git(b"tree", data), size=0))
    return {name: json.dumps(rows[::-1], indent=1).encode() for name, rows in pages.items()}


class CatalogContract(unittest.TestCase):
    def setUp(self):
        self.files = sample.fixture()
        self.pages = _listings(self.files)
        fake = SimpleNamespace(REVISION=sample.REV, SPECS={sample.NAME: sample.SPEC},
                               PINS={sample.NAME: sample.digest(sample.rows(self.files))})
        self.enterContext(patch.object(catalog, "full_source", fake))

    def rejected(self, pages):
        with self.assertRaises(ValueError):
            catalog.authenticate(sample.NAME, sample.REV, pages)

    def test_pin_matches_generated_files_and_omits_absent_and_auxiliary(self):
        actual = catalog.authenticate(sample.NAME, sample.REV, self.pages)
        self.assertEqual(list(actual), sorted(self.files))
        self.assertNotIn(sample.ABSENT, actual)
        for path, size, algorithm, oid in sample.rows(self.files):
            key = path.removeprefix(sample.NAME + "/")
            expected = {"size": size}
            if algorithm == "sha256":
                expected["lfs"] = {"oid": oid}
            else:
                expected["oid"] = oid
            self.assertEqual(actual[key], expected)

    def test_identity_and_exact_page_set(self):
        for key, rev in [(sample.NAME.upper(), sample.REV), (sample.NAME, "main"),
                         ([], sample.REV), (sample.NAME, None)]:
            with self.assertRaises(ValueError):
                catalog.authenticate(key, rev, self.pages)
        for missing in self.pages:
            self.rejected({k: v for k, v in self.pages.items() if k != missing})
        self.rejected({**self.pages, "/labels": self.pages["labels"]})
        self.rejected({**self.pages, "labels": self.pages["layers.zarr"]})
        self.rejected(None)

    def test_self_consistent_forged_tree_does_not_redefine_fill(self):
        for name, replacement in [
            (sample.SMALL, None), (sample.LARGE, None),
            (sample.ABSENT, b"extra"), (sample.STYLE, b"wrong style"),
            (sample.PROV, b"{}"), (sample.ARRAY, b"{}"),
            (sample.SMALL, b"h" * 99_999), (sample.LARGE, b"i" * 100_000),
        ]:
            with self.subTest(name=name):
                files = self.files.copy()
                if replacement is None:
                    del files[name]
                else:
                    files[name] = replacement
                with self.assertRaisesRegex(ValueError, "pinned complete manifest"):
                    catalog.authenticate(sample.NAME, sample.REV, _listings(files))

    def test_json_and_transport_bounds(self):
        top = self.pages[""]
        duplicate = top.replace(b'"oid":', b'"oid": "invalid", "oid":', 1)
        for value in [
            top.decode(), bytearray(top), top[:-1], b"\xff", b"{}", b"[]", duplicate,
            b"[" * 5000 + b"]" * 5000, top + b" " * catalog.PAGE_LIMIT,
        ]:
            self.rejected({**self.pages, "": value})
        for token in [b"false", b"0.0", b"0e0", b"NaN", b"-0", b"1" * 9999]:
            self.rejected({**self.pages, "": top.replace(b'"size": 0', b'"size": ' + token, 1)})

    def test_subtrees_and_auxiliary_schema(self):
        for name, change in [
            ("labels", {"oid": "0" * 40}), ("layers.zarr", {"type": "file"}),
            ("preview.jpg", {"size": 1, "unknown": 2}),
            ("preview.jpg", {"path": sample.NAME + "/../preview.jpg"}),
            ("preview.jpg", {"oid": "e" * 40}),
            ("preview.jpg", {"xetHash": "not hex"}),
            ("preview.jpg", {"type": "symlink"}),
            ("preview.jpg", {"lfs": {"oid": "5" * 64, "size": 3, "pointerSize": True}}),
        ]:
            rows = json.loads(self.pages[""])
            next(r for r in rows if r["path"].endswith("/" + name)).update(change)
            self.rejected({**self.pages, "": sample.encode(rows)})

    def test_disallow_extra_paths_wrong_case_and_duplicate_chunks(self):
        for extra in ["layers.zarr/0.0.3", "layers.zarr/0.0.00", "layers.zarr/0.-1.1",
                      "layers.zarr/.zattrs ", "layers.zarr/../x", "labels/style_a.png"]:
            self.rejected(_listings({**self.files, extra: b"extra"}))
        rows = json.loads(self.pages["layers.zarr"])
        self.rejected({**self.pages, "layers.zarr": sample.encode(rows + [rows[0]])})


if __name__ == "__main__":
    unittest.main()
