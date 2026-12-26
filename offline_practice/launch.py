"""Run a generated offline practice session. No source selection or downloads."""

import argparse
import io
import json
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

# Use the sibling application in this checkout when invoked as a script.
if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import panel
from offline_practice import pattern
from PIL import Image
from selective_cache import _guard, checked_dir, checked_file
from selective_panel import SelectivePanel, _LocalEdits, _preflight


VERSION = "generated-agate-v1"
ENTRY = "Agate-Practice"
KEY = f"Generated/Practice/{ENTRY}"
MARKER = b"Ink Windows generated agate practice v1\n"
LOCAL = {(r, c) for r in (1, 2) for c in (2, 3, 4)}
EDGE = 256
BLOCK_BYTES = 21 * EDGE * EDGE
FILES = {".gitignore", ".offline-practice", "cache", "edits"}


def _png(plane):
    stream = io.BytesIO()
    Image.fromarray(plane).save(stream, format="PNG")
    return stream.getvalue()


def _payloads():
    """Only the six local blocks are generated. Every other block is unavailable."""
    classes, reference = pattern.planes()
    yield "labels/style_A.png", _png(classes)
    yield "labels/origin_label.png", _png(reference)
    array = dict(zarr_format=2, shape=[21, pattern.HEIGHT, pattern.WIDTH],
                 chunks=[21, EDGE, EDGE], dtype="|u1", order="C", fill_value=None,
                 compressor=None, filters=None)
    yield "layers.zarr/.zarray", json.dumps(array, sort_keys=True).encode()
    yield "layers.zarr/.zattrs", json.dumps(
        {"surface_layer_in_this_array": pattern.SURFACE}, sort_keys=True).encode()
    for row, col in sorted(LOCAL):
        yield f"layers.zarr/0.{row}.{col}", pattern.block(row, col).tobytes()


def _inventory(cache, new):
    """Verify the exact recipe on restart. Never repair, adopt or fetch a file."""
    checked_dir(cache, create=new)
    for subdir in ("labels", "layers.zarr"):
        checked_dir(cache / subdir, create=new)
    records = {}
    for name, data in _payloads():
        folder, leaf = name.split("/")
        with _guard(cache / folder) as directory:
            if new:
                directory.publish(leaf, data)
            if directory.read(leaf, len(data), exact=True) != data:
                raise ValueError("Practice data changed. Preserve this project and start a new one.")
        records[name] = {"size": len(data), "lfs": {"oid": panel.sha(data)}}

    with _guard(cache) as root:
        if set(root.names()) != {"layers.zarr", "labels"}:
            raise ValueError("Unexpected files in the practice cache.")
    for subdir in ("labels", "layers.zarr"):
        expected = {Path(name).name for name in records if name.startswith(subdir + "/")}
        with _guard(cache / subdir) as directory:
            if set(directory.names()) != expected:
                raise ValueError("Unexpected practice cache contents.")
    return records


class PracticeViewport(panel.VerifiedViewport):
    """Use the normal reader and byte checks with a fixed, partial local grid."""

    def __init__(self, cache, records):
        self._present = frozenset(records)
        inventory = dict(records)
        for r in range(pattern.HEIGHT // EDGE):
            for c in range(pattern.WIDTH // EDGE):
                inventory.setdefault(f"layers.zarr/0.{r}.{c}", {"size": BLOCK_BYTES})
        # Expose only the two snapshots consumed by SelectivePanel._coverage.
        # The grid has no sparse fills. Missing raw blocks all have a known size.
        self.local = SimpleNamespace(
            _layout={"layers.zarr": {Path(k).name for k in records if k.startswith("layers.zarr/")}},
            _bound={name: (rec["size"],) for name, rec in inventory.items()},
        )
        super().__init__(cache, inventory)

    def _path(self, name):
        if name not in self._present:
            raise FileNotFoundError("Unavailable in this exercise")
        path = self._root / name
        checked_file(path)
        return path


class PracticeEdits(_LocalEdits):
    """Keep this database single-source, including if another launcher opens it."""

    @contextmanager
    def _transaction(self, *, write=False, create=False):
        # The production store normally accepts multiple sources. Here the
        # generated identity and insert guard are committed in one transaction.
        trigger = ("CREATE TRIGGER practice_only BEFORE INSERT ON sources "
                   f"WHEN NEW.source IS NOT '{self.key}' "
                   "BEGIN SELECT RAISE(ABORT, 'Generated practice only'); END")
        with super()._transaction(write=write, create=create) as db:
            first = create and self._database is None
            if not first:
                rows = db.execute("SELECT source, spec FROM sources LIMIT 2").fetchall()
                guard = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' "
                                   "AND name='practice_only'").fetchone()
                if (guard != (trigger,) or len(rows) != 1 or rows[0][0] != self.key
                        or not isinstance(rows[0][1], str)
                        or panel.sha(rows[0][1].encode()) != self.key):
                    raise ValueError("Expected the matching generated practice database.")
            yield db
            if first:
                db.execute(trigger)


class PracticePanel(SelectivePanel):
    """Keep the installed UI and routes. Bind only the generated practice source."""

    def __init__(self, workspace):
        # Deliberately separate from the published dataset loader and inventory.
        # No remote option, transport, registry mutation or real-data fallback.
        if not workspace.name or ".." in workspace.parts:
            raise ValueError("Choose a new direct local folder without parent traversal.")
        root = checked_dir(workspace.absolute(), missing_ok=True)
        new = not root.exists()
        if new:
            if any(root.is_relative_to(panel.ROOT / k) for k in (".git", "upstream")):
                raise ValueError("Choose a dedicated practice folder.")
            root.mkdir(mode=0o700)
            with _guard(root) as folder:
                folder.publish(".gitignore", b"*\n")
        else:
            with _guard(root) as folder:
                if (set(folder.names()) != FILES
                        or folder.read(".offline-practice", len(MARKER), exact=True) != MARKER
                        or folder.read(".gitignore", 2, exact=True) != b"*\n"):
                    raise ValueError("Use a new folder or an intact practice workspace.")
        cache, state = _preflight(root / "cache", root / "edits")
        if not new:
            checked_file(state / "edits.sqlite3")

        records = _inventory(cache, new)
        self.remote, self.coverage = False, True
        self.start, self.box = [512, 256], (512, 512)
        self.position = self.density = None
        self.credit = "Generated mineral pattern for practice. No scans or real annotations."
        self.v = v = PracticeViewport(cache, records)
        v.labels(0, 0, 1, 1)
        v.origin(0, 0, 1, 1)
        identity = dict(revision=VERSION, path=KEY, entry=ENTRY, style="A",
                        surface=v.surface, depth=v.depth, segment_yxhw=None,
                        source_layers_start=None,
                        labels_sha256=records["labels/style_A.png"]["lfs"]["oid"])
        self.state = checked_dir(state, create=new)
        self.store = PracticeEdits(self.state, identity, v.width, v.height)
        self.info = dict(lamina=ENTRY, segmento=ENTRY, base=f"Generated/segments/{ENTRY}",
                         rollo="Generated", scroll="Generated", cara="synthetic",
                         run_id=VERSION, origen="Generated practice only", dataset_path=KEY,
                         orientacion={"correccion": [0, 0, 0], "clase": "SIN_CORRECCION"},
                         source_grid=identity, attribution=self.credit, synthetic=True)
        if new:
            with _guard(root) as folder:
                folder.publish(".offline-practice", MARKER)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", type=Path, required=True,
                        help="A new local folder or the same practice folder on restart")
    args = parser.parse_args(argv)
    try:
        if panel.sha(panel.CORE.read_bytes()) != panel.CORE_HASH:
            parser.error("Supply the exact pinned editor core as described in the project README.")
        print("Generated practice only. No remote source. Edits stay local.",
              file=sys.stderr, flush=True)
        view = PracticePanel(args.workspace)
        with panel.server_for(view) as server:
            print(f"http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except ValueError as exc:
        parser.error(str(exc))
    except (OSError, RuntimeError, sqlite3.Error):
        parser.error("Cannot open the practice folder or editor. Check the pinned core and "
                     "local permissions. Preserve interrupted folders and use a fresh path.")


if __name__ == "__main__":
    main()
