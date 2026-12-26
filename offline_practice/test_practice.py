"""Generated-only checks. Run from the checkout with python -B -m unittest offline_practice.test_practice."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from offline_practice.launch import PracticePanel
from editing.edits import EditStore, StaleEdit


class PracticeTest(unittest.TestCase):
    def setUp(self):
        # The production folder guard requires direct paths on a local filesystem.
        temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "lesson"

    def test_window_and_reopen(self):
        view = PracticePanel(self.root)
        self.assertFalse(view.config()["remote"])
        grid = view.config()["coverage"]
        self.assertEqual(sum(value == -1 for row in grid for value in row), 6)
        self.assertFalse(any(value == 0 for row in grid for value in row))
        with self.assertRaises(FileNotFoundError):
            view.window(640, 384, 0)
        self.assertEqual(view.v.stats()["ct_fills"], 0)

        rect = (640, 256, 0)
        rev, data = view.window(*rect)
        n = 512 * 512
        original = data[n:2*n]
        reference = data[2*n:3*n]
        edited = bytearray(data[3*n:])
        self.assertEqual(edited, original)
        for j in range(-3, 4):
            for i in range(-3, 4):
                if i*i + j*j <= 9:
                    p = (256+j)*512 + 256+i
                    self.assertEqual((original[p], reference[p]), (0, 1))
                    edited[p] = 1
        result = view.save(*rect, rev, bytes(edited))
        self.assertEqual(result["changed"], 29)
        with self.assertRaises(StaleEdit):
            view.save(*rect, rev, original)

        reopened = PracticePanel(self.root)
        self.assertEqual(reopened.window(*rect)[1], data[:3*n] + edited)
        self.assertEqual(reopened.window(640, 256, 1)[1][3*n:], original)
        self.assertEqual(reopened.window(512, 256, 0)[1][3*n + 256*512 + 384], 1)

        # The ordinary editor can store several sources. This project cannot.
        with self.assertRaises(sqlite3.IntegrityError):
            EditStore(self.root / "edits" / "edits.sqlite3",
                      {"entry": "Other-generated-example"}, 2048, 1536)

    def test_reject_unrelated_folder(self):
        self.root.mkdir()
        with self.assertRaises(ValueError):
            PracticePanel(self.root)
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
