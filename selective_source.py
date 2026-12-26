"""Authenticated selective source for Ink Windows's unchanged native-grid reader."""

import json

import full_source
import panel
from selective_cache import Cache, checked_dir, checked_file
from selective_catalog import SUFFIXES, authenticate
from selective_transport import PinnedHF


class _OnDemand(panel.VerifiedViewport):
    def __init__(self, cache, key, inventory, transport):
        self.local = cache
        self._key_path = key
        self._transport = transport
        self.reference = inventory
        headers = {name: self._get(name, 16384) for name in sorted(full_source._HEADERS)}
        full_source._validate_headers(headers, key)
        self.position = json.loads(headers["provenance.json"])["position_in_segment_yxhw"]
        self.labels_sha256 = inventory["labels/style_A.png"]["lfs"]["oid"]
        # Pass exactly the bytes just verified and inspected to the base decoder.
        self._opening = headers
        super().__init__(cache.root, inventory)
        self._opening = {}

    def _get(self, name, limit):
        info = self.reference.get(name)
        if not info or info["size"] > limit:
            raise ValueError("Unexpected file or size in pinned source")

        def fetch():
            if self._transport is None:
                raise FileNotFoundError("This stored object is unavailable offline")
            return self._transport.read(self._key_path, name, info)

        # Cache.read authenticates both new objects and existing disk hits.
        return self.local.read(name, info, fetch)

    def _path(self, name):
        # Never resolve a possibly linked leaf before the cache checks it.
        if name not in self.reference:
            self.local.assert_absent(name)
        return self._root / name

    def _read(self, path, limit):
        name = path.relative_to(self._root).as_posix()
        if name in self._opening:
            return self._opening[name]
        return self._get(name, limit)

    def stats(self):
        return dict(super().stats(), access=self.local.stats())


def open_source(key, cache, remote, transport=None):
    """Bind only an approved entry. Offline mode cannot fall back to the network."""
    if (type(remote) is not bool or type(key) is not str or key not in full_source.PINS
            or key not in full_source.SPECS or panel.REV != full_source.REVISION):
        raise ValueError("Choose an approved pinned Ink Windows source and explicit mode")
    if not remote:
        if transport is not None:
            raise ValueError("Offline cache does not accept a transport")
        # Do not initialize an empty directory on a cache-only open.
        checked_file(checked_dir(cache) / ".b39-cache")
    elif transport is None:
        transport = PinnedHF()

    local = Cache(cache, key, full_source.REVISION)

    def page(suffix):
        if transport is None:
            raise FileNotFoundError("This entry has no complete cached catalog")
        return transport.page(key, suffix)

    pages = {s: local.page(s, lambda s=s: page(s)) for s in SUFFIXES}
    inventory = authenticate(key, full_source.REVISION, pages)
    local.bind(inventory)
    view = _OnDemand(local, key, inventory, transport)
    h, w, family, _, _ = full_source.SPECS[key]
    start = [(n // 512 - 1) * 256 for n in (w, h)]
    return view, start, full_source._CREDITS[family]
