"""Generated selective coverage workflows. No server, browser or external data."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import full_source
from selective_panel import SelectivePanel, parser
import test_full_source as sample
from test_selective_panel import _generated
from test_selective_source import InventedSource


EDGE = "layers.zarr/0.1.2"
WARM = [[-1, -1, 0], [0, 0, -1]]


class Coverage(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=Path(__file__).resolve().parent)))
        self.cache, self.state = root / "cache", root / "state"
        self.enterContext(patch("selective_transport._connect", side_effect=AssertionError("Network")))
        self.enterContext(patch.dict(full_source.SPECS, {sample.NAME: sample.SPEC}, clear=True))
        self.enterContext(patch.dict(full_source.PINS, {}, clear=True))

    def start(self, *, sparse=False, **options):
        files, _ = _generated()
        if sparse:
            del files[sample.SMALL], files[sample.LARGE]
        full_source.PINS[sample.NAME] = sample.digest(sample.rows(files))
        self.site = InventedSource(files)
        self.pages = self.enterContext(patch.object(self.site, "page", wraps=self.site.page))
        view = self.reopen(remote=True, **options)
        self.assertEqual(self.pages.call_count, 3)
        self.assertCountEqual(self.site.reads, [sample.PROV, sample.ATTRS, sample.ARRAY,
                                               sample.STYLE, sample.ORIGIN])
        return view

    def reopen(self, remote=False, **options):
        return SelectivePanel(sample.NAME, self.cache, self.state, remote=remote,
                              transport=self.site if remote else None, **options)

    def check_grid(self, view, expected):
        before = view.v.stats(), self.site.reads.copy()
        for _ in range(2):
            grid = json.loads(json.dumps(view.config()))["coverage"]
            self.assertEqual(grid, expected)
            self.assertTrue(all(type(n) is int for row in grid for n in row))
        self.assertEqual((view.v.stats(), self.site.reads), before)
        self.assertEqual(self.pages.call_count, 3)

    def test_explicit_opt_in_for_both_modes(self):
        self.start()
        args = ["--entry", sample.NAME, "--cache", str(self.cache), "--state", str(self.state)]
        for mode in ("--cached", "--remote"):
            self.assertFalse(parser().parse_args([*args, mode]).coverage)
            self.assertTrue(parser().parse_args([*args, mode, "--coverage"]).coverage)
        with self.assertRaises(ValueError):
            self.reopen(coverage=1)

    def test_one_pixel_across_boundary_offline_then_retry(self):
        view = self.start(coverage=True)
        ordinary = self.reopen(remote=True)
        config = ordinary.config()
        self.assertNotIn("coverage", config)
        sizes = [len(self.site.files[key]) for key in (sample.SMALL, sample.LARGE, EDGE)]
        left, middle, right = sizes
        self.check_grid(view, [[left, middle, 0], [0, 0, right]])
        self.assertEqual({k: v for k, v in view.config().items() if k != "coverage"}, config)
        self.assertEqual(view.marks(), ordinary.marks())
        self.assertEqual(view.v.stats()["ct_requests"], 0)

        first = view.window(0, 0, 0)
        partial = [[-1, -1, 0], [0, 0, right]]
        self.check_grid(view, partial)
        self.assertEqual(self.site.reads[5:], [sample.SMALL, sample.LARGE])
        cached = self.reopen(coverage=True)
        self.check_grid(cached, partial)
        self.assertEqual(cached.window(0, 0, 0), first)
        with self.assertRaises(FileNotFoundError):
            cached.window(1, 0, 0)
        self.check_grid(cached, partial)
        self.assertEqual(cached.v.stats()["access"]["payload_fetches"], 0)

        retry = self.reopen(remote=True, coverage=True)
        edge = self.site.files.pop(EDGE)
        with self.assertRaises(FileNotFoundError):
            retry.window(1, 0, 0)
        self.check_grid(retry, partial)
        self.assertFalse((self.cache / EDGE).exists())
        self.site.files[EDGE] = edge
        shifted = retry.window(1, 0, 0)
        self.check_grid(retry, WARM)
        self.assertEqual(shifted[1][511 * 512:512 * 512 - 1], bytes(511))
        self.assertGreater(shifted[1][512 * 512 - 1], 0)
        final = self.reopen(coverage=True)
        self.check_grid(final, WARM)
        self.assertEqual(final.window(1, 0, 0), shifted)
        final.window(256, 0, 9)
        with self.assertRaises(ValueError):
            final.window(257, 0, 0)
        self.check_grid(final, WARM)
        self.assertEqual(self.site.reads[5:], [sample.SMALL, sample.LARGE, EDGE, EDGE])

    def test_partial_failure_only_counts_published_blocks(self):
        view = self.start(coverage=True)
        remaining = len(self.site.files[EDGE])
        self.site.files[EDGE] = b"truncated"
        with self.assertRaises(ValueError):
            view.window(1, 0, 0)
        self.check_grid(view, [[-1, -1, 0], [0, 0, remaining]])
        cached = self.reopen(coverage=True)
        self.check_grid(cached, [[-1, -1, 0], [0, 0, remaining]])
        cached.window(0, 0, 0)
        self.assertEqual(self.site.reads[5:], [sample.SMALL, sample.LARGE, EDGE])

    def test_entire_window_is_authenticated_fill(self):
        self.start(sparse=True)
        view = self.reopen(coverage=True)
        grid = [[0, 0, 0], [0, 0, len(self.site.files[EDGE])]]
        self.check_grid(view, grid)
        self.assertEqual(view.window(0, 0, 0)[1][:512 * 512], bytes(512 * 512))
        self.assertEqual(view.v.stats()["ct_fills"], 4)
        self.check_grid(view, grid)
        self.assertEqual(len(self.site.reads), 5)

    def test_local_estimate_does_not_bypass_verification(self):
        self.start().window(1, 0, 0)
        path = self.cache / EDGE
        path.write_bytes(bytes(path.stat().st_size))
        view = self.reopen(remote=True, coverage=True)
        self.check_grid(view, WARM)
        with self.assertRaisesRegex(ValueError, "content mismatch"):
            view.window(1, 0, 0)
        self.assertEqual(self.site.reads[5:], [sample.SMALL, sample.LARGE, EDGE])


if __name__ == "__main__":
    unittest.main()
