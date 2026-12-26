"""Offline contract tests for full_source. Run with the module on PYTHONPATH.

All inputs here are invented. Binary markers exercise inventory verification
only. No image decoder, real entry, remote service or training data is used.
"""

import hashlib
import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import full_source as source


REV = "f27362f14f7c93902555164d56b6c1e2131c994a"
NAME = "SAMPLE/segment/trial"
SPEC = (512, 768, "retraced_9um", (14, 51), 11)
PROV, ATTRS, ARRAY = "provenance.json", "layers.zarr/.zattrs", "layers.zarr/.zarray"
STYLE, ORIGIN = "labels/style_A.png", "labels/origin_label.png"
SMALL, LARGE, ABSENT = "layers.zarr/0.0.0", "layers.zarr/0.0.1", "layers.zarr/0.1.1"


def encode(obj):
    return json.dumps(obj, separators=(",", ":")).encode("ascii")


def fixture():
    return {
        PROV: encode({
            "dataset": "ink-labels-clean", "scroll": "SAMPLE", "segment": "segment",
            "entry": "trial", "um_per_px": 9.362, "size_hw": [512, 768],
            "position_in_segment_yxhw": [14, 51, 512, 768], "sonar_exam_region": False,
            "origin_label": {"family": "retraced_9um"}, "scan_layers": {"layers_included": True},
            "agreement_sources": {"origin_label": {
                "origin": "trial", "role": "truth", "type": "label", "weights_sha256": None,
            }},
            "class_values": {"0": "sure background", "1": "sure ink", "2": "ignore",
                             "255": "outside papyrus"},
            "license": "CC BY-NC 4.0 (Vesuvius Challenge scan data and derived labels)",
        }),
        ATTRS: encode({"layers_from_source": [3, 24], "source_layers": 28,
                       "surface_layer_in_this_array": 11, "um_per_px": 9.362}),
        ARRAY: encode({
            "shape": [21, 512, 768], "chunks": [21, 256, 256], "dtype": "|u1",
            "fill_value": 0, "order": "C", "filters": None, "dimension_separator": ".",
            "compressor": {"id": "blosc", "cname": "zstd", "clevel": 5,
                           "shuffle": 2, "blocksize": 0}, "zarr_format": 2,
        }),
        STYLE: b"style-A", ORIGIN: b"tracing",
        SMALL: b"g" * 99_999, LARGE: b"l" * 100_000, "layers.zarr/0.1.2": b"edge" * 8,
    }


def rows(files):
    """Independent reference for sorted repository identities, including the Git blob header."""
    result = []
    for key, data in sorted(files.items()):
        size = len(data)
        if key.startswith("labels/") or (key.startswith("layers.zarr/0.") and size >= 100_000):
            algo, oid = "sha256", hashlib.sha256(data).hexdigest()
        else:
            algo = "git-blob-sha1"
            oid = hashlib.sha1(b"blob %d\x00" % size + data).hexdigest()
        result.append([NAME + "/" + key, size, algo, oid])
    return result


def digest(records):
    return hashlib.sha256(encode(records)).hexdigest()


@contextmanager
def tree(files, name=NAME):
    # Keep all scratch files beside this test. Do not require a writable dataset.
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        entry = Path(tmp) / name
        for key, data in reversed(list(files.items())):
            path = entry / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        yield entry


class ReleaseScope(unittest.TestCase):
    def test_fixed_scope(self):
        names = {
            "PHerc0306B/w074_retraced/w074_retraced",
            "PHerc0500P2/ir_500P2front/ir_500P2front",
            "PHerc0139/w041/w041",
            "PHerc0500P2/0500P2_20250825181859v/0500P2_20250825181859v",
            "PHerc0139/w035/w035v", "PHerc0139/w039/w039v",
            "PHerc0139/w040/w040v", "PHerc0139/w030/w030v",
        }
        self.assertEqual(source.REVISION, REV)
        self.assertEqual(set(source.PINS), names)
        self.assertEqual(set(source.SPECS), names)
        self.assertEqual(len(set(source.PINS.values())), len(names))
        for pin in source.PINS.values():
            self.assertRegex(pin, r"^[0-9a-f]{64}\Z")


class LocalContract(unittest.TestCase):
    def setUp(self):
        self.files = fixture()
        self.enterContext(patch.dict(source.SPECS, {NAME: SPEC}, clear=True))
        self.enterContext(patch.dict(source.PINS, {NAME: digest(rows(self.files))}, clear=True))

    def rejected(self, entry, rev=REV):
        with self.assertRaises((ValueError, OSError)):
            source.load_local(entry, rev)

    def reject_files(self, files, *, repin=False):
        # Re-pin selected malformed fixtures to exercise structural checks even
        # when the digest of every supplied byte is exactly as expected.
        pin = digest(rows(files)) if repin else source.PINS[NAME]
        with patch.dict(source.PINS, {NAME: pin}), tree(files) as entry:
            self.rejected(entry)

    def test_sparse_inventory_and_hash_boundary(self):
        with tree(self.files) as entry:
            inventory, start, credit = source.load_local(entry, REV)
            self.assertEqual(list(start), [0, 0])
            self.assertIsInstance(credit, str)
            self.assertEqual(set(inventory), set(self.files))
            self.assertNotIn(ABSENT, inventory)
            for path, size, algo, oid in rows(self.files):
                item = inventory[path.removeprefix(NAME + "/")]
                self.assertEqual(item["size"], size)
                if algo == "sha256":
                    self.assertEqual(item["lfs"]["oid"], oid)
                else:
                    self.assertNotIn("lfs", item)
                    self.assertEqual(item["oid"], oid)
            # A verified positive followed by deletion must fail on cold reopen.
            (entry / SMALL).unlink()
            self.rejected(entry)

    def test_alternate_surface_and_unknown_placement(self):
        spec = (512, 1024, "hum9_others", None, 10)
        p, z, a = (json.loads(self.files[key]) for key in (PROV, ARRAY, ATTRS))
        p.update(size_hw=[512, 1024], position_in_segment_yxhw=None,
                 origin_label={"family": "hum9_others"})
        z["shape"] = [21, 512, 1024]
        a.update(surface_layer_in_this_array=10, layers_from_source=[10, 31], source_layers=41)
        files = {**self.files, PROV: encode(p), ARRAY: encode(z), ATTRS: encode(a)}
        with patch.dict(source.SPECS, {NAME: spec}):
            with patch.dict(source.PINS, {NAME: digest(rows(files))}), tree(files) as entry:
                _, start, credit = source.load_local(entry, REV)
                self.assertEqual(list(start), [256, 0])
                self.assertTrue(credit.strip())
            self.reject_files({**files, ATTRS: self.files[ATTRS]}, repin=True)
            # Unknown segment placement cannot be inferred from a local (0, 0).
            p["position_in_segment_yxhw"] = [0, 0, 512, 1024]
            self.reject_files({**files, PROV: encode(p)}, repin=True)

    def test_revision_and_exact_identity(self):
        with tree(self.files) as entry:
            for rev in ("", "main", REV[:12], REV.upper(), "1" * 40, None):
                with self.subTest(revision=rev):
                    self.rejected(entry, rev)
            alias = entry.parent / "other"
            alias.mkdir()
            self.rejected(alias / ".." / entry.name)
        for name in ("SAMPLE/segment/TRIAL", "OTHER/segment/trial", "SAMPLE/other/trial"):
            with self.subTest(name=name), tree(self.files, name) as entry:
                self.rejected(entry)

    def test_every_manifest_field_is_bound(self):
        with tree(self.files) as entry:
            for column, bad in enumerate(("other/labels/origin_label.png", 1, "sha1", "0" * 64)):
                records = rows(self.files)
                records[0][column] = bad
                with self.subTest(column=column), patch.dict(source.PINS, {NAME: digest(records)}):
                    self.rejected(entry)

    def test_missing_truncated_replaced_or_reformatted(self):
        for key, data in self.files.items():
            with self.subTest(missing=key):
                self.reject_files({k: v for k, v in self.files.items() if k != key})
            with self.subTest(truncated=key):
                self.reject_files({**self.files, key: data[:-1]})
        for key, data in ((STYLE, self.files[ORIGIN]), (ORIGIN, self.files[STYLE]),
                          (SMALL, b"x" * 99_999), (LARGE, b"y" * 100_000),
                          (ATTRS, self.files[ATTRS] + b"\n")):
            with self.subTest(replaced=key):
                self.reject_files({**self.files, key: data})

    def test_only_the_pinned_absences_are_fill(self):
        drawn_blank = {**self.files, ABSENT: b"\0" * 32}
        self.reject_files(drawn_blank)
        # Preserving file count, sizes and bytes while moving a key is also wrong.
        moved = dict(self.files)
        moved[ABSENT] = moved.pop(SMALL)
        self.reject_files(moved)

    def test_unknown_files_and_noncanonical_coordinates(self):
        for key in ("manifest.json", "labels/style_B.png", "layers.zarr/0.01.1",
                    "layers.zarr/0.2.0", "layers.zarr/0.0.3", "layers.zarr/1.0.0",
                    "layers.zarr/0/1/1", "layers.zarr/.zgroup"):
            with self.subTest(unknown=key):
                self.reject_files({**self.files, key: b"extra" * 5}, repin=True)
        with tree(self.files) as entry:
            (entry / "layers.zarr" / "unknown").mkdir()
            self.rejected(entry)

    def test_required_structure_and_size_bounds(self):
        no_chunks = {k: v for k, v in self.files.items() if not k.startswith("layers.zarr/0.")}
        self.reject_files(no_chunks, repin=True)
        for key in (ATTRS, ARRAY, PROV, STYLE, ORIGIN):
            with self.subTest(missing=key):
                self.reject_files({k: v for k, v in self.files.items() if k != key}, repin=True)
        for key, size in ((SMALL, 0), (ORIGIN, 0), (LARGE, 21 * 256 * 256 + 17),
                          (STYLE, (1 << 20) + 1)):
            with self.subTest(key=key, size=size):
                self.reject_files({**self.files, key: b"x" * size}, repin=True)

    def test_eligibility_and_registration_even_with_matching_digest(self):
        for key, field, value in (
            (PROV, "sonar_exam_region", True), (PROV, "sonar_exam_region", 0),
            (PROV, "sonar_exam_region", "false"), (PROV, "sonar_exam_region", None),
            (PROV, "dataset", "other"), (PROV, "scroll", "OTHER"),
            (PROV, "segment", "other"), (PROV, "entry", "other"),
            (PROV, "origin_label.family", "other"), (PROV, "license", "unverified"),
            (PROV, "agreement_sources.origin_label.weights_sha256", "1" * 64),
            (PROV, "agreement_sources.origin_label.role", "prediction"),
            (PROV, "scan_layers.layers_included", 1), (PROV, "class_values.2", "ink"),
            (PROV, "size_hw", [768, 512]), (PROV, "position_in_segment_yxhw", [51, 14, 512, 768]),
            (ATTRS, "surface_layer_in_this_array", 10), (ATTRS, "source_layers", 23),
            (ATTRS, "layers_from_source", [3, 23]), (ATTRS, "um_per_px", 10),
            (ARRAY, "shape", [21, 768, 512]), (ARRAY, "chunks", [21, 128, 256]),
            (ARRAY, "fill_value", 255), (ARRAY, "fill_value", False), (ARRAY, "fill_value", None),
            (ARRAY, "dimension_separator", "/"), (ARRAY, "dtype", "|i1"),
            (ARRAY, "compressor.cname", "other"),
        ):
            with self.subTest(file=key, field=field, value=value):
                doc = current = json.loads(self.files[key])
                *parents, leaf = field.split(".")
                for parent in parents:
                    current = current[parent]
                current[leaf] = value
                self.reject_files({**self.files, key: encode(doc)}, repin=True)

    def test_ambiguous_or_missing_exam_flag(self):
        prov = json.loads(self.files[PROV])
        del prov["sonar_exam_region"]
        self.reject_files({**self.files, PROV: encode(prov)}, repin=True)
        duplicate = b'{"sonar_exam_region":true,' + self.files[PROV][1:]
        self.reject_files({**self.files, PROV: duplicate}, repin=True)

    def test_external_hard_link(self):
        with tree(self.files) as entry:
            try:
                os.link(entry / ORIGIN, entry.parents[2] / "alias")
            except OSError as error:
                self.skipTest(f"Hard links unavailable on this filesystem ({error})")
            self.rejected(entry)

    def test_external_symlink_with_matching_bytes(self):
        with tree(self.files) as entry:
            external = entry.parents[2] / "same-bytes"
            external.write_bytes(self.files[STYLE])
            (entry / STYLE).unlink()
            try:
                (entry / STYLE).symlink_to(external)
            except OSError as error:
                self.skipTest(f"Symbolic links unavailable on this filesystem ({error})")
            self.rejected(entry)


if __name__ == "__main__":
    unittest.main()
