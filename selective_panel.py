"""Open a pinned ink-label entry with on-demand CT or an offline cache."""

import argparse
import os
from pathlib import Path
import sqlite3
import sys

import panel
from full_source import PINS, REVISION
from editing.edits import _APP_ID
from selective_cache import CacheRenameError, checked_dir, checked_file
from selective_source import open_source


def _root(value):
    path = Path(value)
    if not path.name or ".." in path.parts or (path.anchor and not path.is_absolute()):
        raise ValueError("Supply a direct local path")
    return checked_dir(path.absolute(), missing_ok=True)


def _overlap(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def _check_state(state):
    """Use a dedicated local Ink Windows state. Reject aliases before SQLite opens."""
    checked_dir(state)
    # SQLite can remove an orphan sidecar or initialize an unrelated empty
    # file on open. Check the directory before making even a read connection.
    names = {p.name for p in state.iterdir()}
    if names - {"edits.sqlite3", "exports"}:
        raise ValueError("Unexpected edit files or SQLite sidecars. Preserve this folder for recovery.")
    if "exports" in names:
        checked_dir(state / "exports")
    if not names:
        return None
    if "edits.sqlite3" not in names:
        raise ValueError("Existing exports lack their Ink Windows edit database")
    db = state / "edits.sqlite3"
    info = checked_file(db)
    with db.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("The edit database path changed")
        header = stream.read(100)
    if (len(header) != 100 or header[:16] != b"SQLite format 3\0"
            or header[18:20] != b"\x01\x01" or int.from_bytes(header[68:72], "big") != _APP_ID):
        raise ValueError("Use a new edit folder or a closed Ink Windows edit database")
    return info


def _preflight(cache, state):
    cache, state = _root(cache), _root(state)
    if (_overlap(cache, state) or any(
            _overlap(path, panel.ROOT / folder)
            for path in (cache, state) for folder in (".git", "upstream"))):
        raise ValueError("Keep the cache, edits and checkout separate")
    if state.exists():
        _check_state(state)
    return cache, state


class _LocalEdits(panel.EditStore):
    def __init__(self, state, *args):
        self._home = state
        self._database = _check_state(state)
        self._original = state.lstat()
        super().__init__(state / "edits.sqlite3", *args)
        self._database = checked_file(self.path)

    def _transaction(self, **options):
        current = _check_state(self._home)
        if ((current is None) != (self._database is None)
                or (current is not None and not os.path.samestat(current, self._database))
                or self.path != self._home / "edits.sqlite3"
                or not os.path.samestat(self._original, self._home.lstat())):
            raise ValueError("The edit database path changed")
        return super()._transaction(**options)


class SelectivePanel(panel.Panel):
    """Use the existing panel protocol, SQLite identity and full-grid exporter."""

    def __init__(self, key, cache, state, *, remote, transport=None, coverage=False):
        if (type(remote) is not bool or type(key) is not str
                or key not in PINS or panel.REV != REVISION):
            raise ValueError("Choose a supported entry, revision and explicit access mode")
        if type(coverage) is not bool:
            raise ValueError("Choose an explicit coverage mode")
        self.coverage = coverage
        self.remote = remote
        cache, state = _preflight(cache, state)
        v, start, extra_credit = open_source(key, cache, remote, transport=transport)
        self._bind(key, state, v, start, extra_credit)

    def _bind(self, key, state, v, start, extra_credit):
        sample, segment, name = key.split("/")
        self.v, self.start, self.position = v, start, v.position
        self.credit = panel.CREDIT + extra_credit
        self.box = min(512, v.width), min(512, v.height)
        self.density = None
        # Decode both pinned planes before opening state. No CT is needed here.
        v.labels(0, 0, 1, 1)
        v.origin(0, 0, 1, 1)
        identity = dict(revision=REVISION, path=key, style="A", entry=name,
                        surface=v.surface, depth=v.depth, source_layers_start=v.layer_start,
                        segment_yxhw=self.position, labels_sha256=v.labels_sha256)
        self.state = checked_dir(state, create=True)
        self.store = _LocalEdits(self.state, identity, v.width, v.height)
        base = f"{sample}/segments/{name}"
        self.info = dict(
            lamina=name, segmento=name, base=base, rollo=sample, scroll=sample,
            cara="unknown", run_id="inklabels_" + name, directorio_fuente=base + "/ink-detection",
            malla_sha256=panel.sha(("ink-labels:" + key).encode()),
            orientacion=dict(correccion=[0, 0, 0], clase="SIN_CORRECCION"),
            origen="ink-labels dataset style A", dataset_path=key, source_grid=identity,
            attribution=self.credit, um_per_px=v.um_per_px, source_segment=segment,
            um_por_px=v.um_per_px,
        )

    def config(self):
        # Network disclosure belongs in the UI and must not change export provenance.
        notice = ("On-demand mode. Missing CT blocks are requested from Hugging Face. "
                  "Edits stay local." if self.remote else
                  "Offline cache. Uncached CT blocks are unavailable. Edits stay local.")
        result = dict(super().config(), remote=self.remote, credit=self.credit + " " + notice)
        if self.coverage:
            result["coverage"] = self._coverage()
        return result

    def _coverage(self):
        """Estimate from bound records and audited names. No directory or payload reads."""
        # One 256-square object spans all depths. Local names do not prove integrity.
        cache = self.v.local
        present = cache._layout["layers.zarr"].copy()

        def block(row, col):
            name = f"0.{row}.{col}"
            record = cache._bound.get("layers.zarr/" + name)
            if record is None:
                return 0  # Authenticated sparse fill
            return -1 if name in present else record[0]

        return [[block(row, col) for col in range((self.v.width + 255) // 256)]
                for row in range((self.v.height + 255) // 256)]


def parser():
    args = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    args.add_argument("--entry", required=True, choices=sorted(PINS),
                      help="Exact entry ID at revision " + REVISION)
    args.add_argument("--cache", required=True, type=Path,
                      help="Private cache directory under an existing local parent")
    args.add_argument("--state", required=True, type=Path,
                      help="Separate private Ink Windows edit directory under an existing local parent")
    args.add_argument("--coverage", action="store_true",
                      help="Show estimated local CT coverage and missing compressed bytes "
                           "in the local panel. Cached names do not guarantee availability.")
    mode = args.add_mutually_exclusive_group(required=True)
    mode.add_argument("--remote", action="store_true",
                      help="Allow requests for missing pinned files from Hugging Face. "
                           "Block names can reveal the area viewed. Edits stay local.")
    mode.add_argument("--cached", action="store_true",
                      help="Use only cached files. Uncached stored CT is an error.")
    return args


def main(argv=None):
    args = parser()
    opts = args.parse_args(argv)
    try:
        if panel.sha(panel.CORE.read_bytes()) != panel.CORE_HASH:
            args.error("The pinned annotation core is missing or differs")
        if opts.remote:
            print("On-demand access to Hugging Face. Requested blocks can reveal viewed "
                  "locations. Edits stay local.", file=sys.stderr, flush=True)
        else:
            print("Offline cache only. Edits stay local.", file=sys.stderr, flush=True)
        view = SelectivePanel(opts.entry, opts.cache, opts.state, remote=opts.remote,
                              coverage=opts.coverage)
        with panel.server_for(view) as server:
            print(f"http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except (ValueError, CacheRenameError) as exc:
        args.error(str(exc))
    except (OSError, RuntimeError, sqlite3.Error):
        args.error("Unable to open the pinned source or local state. "
                   "Check the access mode, cache, editor core and edit directory.")


if __name__ == "__main__":
    main()
