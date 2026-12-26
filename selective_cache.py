"""Private incremental storage for the eight pinned Ink Windows entries.

Use a separate, empty cache on a trusted local disk. One writer per cache.
No credential, URL, dataset or editor-state handling. The caller authenticates
catalog pages before bind(). A read verifies the bytes returned to its caller.
A corrupt hit is an error. Nothing in an existing cache is overwritten.
"""

import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
from contextlib import contextmanager, ExitStack
from threading import Lock

from full_source import PINS, REVISION, SPECS


_PAGE_LIMIT = 262_144
_PAGES = {"": ".catalog.json", "labels": ".catalog-labels.json",
          "layers.zarr": ".catalog-layers.json"}
_MARKER = ".b39-cache"
_HEADERS = frozenset(("provenance.json", "layers.zarr/.zarray", "layers.zarr/.zattrs"))
_LABELS = frozenset(("labels/style_A.png", "labels/origin_label.png"))
_FOLDERS = ("labels", "layers.zarr")
_FLAGS = getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)


if os.name == "nt":
    from ctypes import wintypes as wt

    _win = ctypes.WinDLL("kernel32", use_last_error=True)
    _win.CreateFileW.argtypes = (wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID,
                                 wt.DWORD, wt.DWORD, wt.HANDLE)
    _win.CreateFileW.restype = wt.HANDLE
    _win.CloseHandle.argtypes = (wt.HANDLE,)
    _win.CloseHandle.restype = wt.BOOL
    _win.GetDriveTypeW.argtypes = (wt.LPCWSTR,)
    _win.GetDriveTypeW.restype = wt.UINT

    def _hold(stack, path):
        # FILE_READ_ATTRIBUTES, share read only, OPEN_EXISTING.
        # Open the reparse point itself. Deny moves during this operation.
        handle = _win.CreateFileW(str(path), 128, 1, None, 3, 0x02200000, None)
        if handle == wt.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        stack.callback(_win.CloseHandle, handle)


def _absolute(path):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts or path.anchor.startswith(("//", "\\\\")):
        raise ValueError("Expected an absolute direct local path")
    if os.name == "nt":
        if (not re.fullmatch(r"[A-Za-z]:\\", path.anchor)
                or _win.GetDriveTypeW(path.anchor) != 3):
            raise ValueError("Choose a fixed local drive")
        for part in path.parts[1:]:
            if (part.endswith((" ", ".")) or re.search(r'[\x00-\x1f:<>|?*"]', part)
                    or re.fullmatch(r"(?i)CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]",
                                    part.partition(".")[0].rstrip(" "))):
                raise ValueError("Invalid or reserved Windows path component")
    return path


def _identity(info):
    return info.st_dev, info.st_ino


def _verify_kind(info, folder=False):
    valid = stat.S_ISDIR(info.st_mode) if folder else (
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    if not valid or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Expected a direct directory or an unlinked regular file")
    return info


def _canonical(path):
    actual = path.resolve(strict=True)
    if path.anchor.casefold() != actual.anchor.casefold() or path.parts[1:] != actual.parts[1:]:
        raise ValueError("Use the exact local path spelling")


@contextmanager
def _guard(path, *, create=False, missing_ok=False, parent_id=None):
    """Walk without following links. Keep the ancestors open through local I/O."""
    path = _absolute(path)
    with ExitStack() as stack:
        fd = None
        for current in (*reversed(path.parents), path):
            local = current if os.name == "nt" or fd is None else current.name
            try:
                info = os.stat(local, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                if current != path or not (create or missing_ok):
                    raise
                _canonical(path.parent)
                if not create:
                    yield None
                    return
                os.mkdir(local, 0o700, dir_fd=fd)
                info = os.stat(local, dir_fd=fd, follow_symlinks=False)
            _verify_kind(info, folder=True)
            if os.name == "nt":
                _hold(stack, current)
                held = current.lstat()
            else:
                fd = os.open(local, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                stack.callback(os.close, fd)
                held = os.fstat(fd)
            if _identity(_verify_kind(held, folder=True)) != _identity(info):
                raise ValueError("Local directory changed during access")
            if current == path.parent and parent_id is not None and _identity(held) != parent_id:
                raise ValueError("Cache parent replaced")
        _canonical(path)
        yield _Directory(path, fd, _identity(held))


def checked_dir(path, *, create=False, missing_ok=False):
    """Require exact parents. Optionally allow or create just the last directory."""
    with _guard(path, create=create, missing_ok=missing_ok):
        return Path(path)


def checked_file(path):
    path = _absolute(path)
    with _guard(path.parent) as folder:
        info = folder.stat(path.name)
        _canonical(path)
        return info


class CacheRenameError(OSError):
    """A rejected no-overwrite operation with a path-free operator message."""


def _rename_exclusive(source, target, fd):
    if os.name == "nt":
        os.rename(source, target)  # Windows refuses an existing destination.
        return
    # Never fall back to os.replace or a check followed by POSIX rename.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        rename, flags = libc.renameat2, 1  # RENAME_NOREPLACE
    elif sys.platform == "darwin" and hasattr(libc, "renameatx_np"):
        rename, flags = libc.renameatx_np, 4  # RENAME_EXCL
    else:
        raise OSError("No exclusive rename available for this cache")
    if rename(fd, os.fsencode(source), fd, os.fsencode(target), flags):
        code = ctypes.get_errno()
        if sys.platform.startswith("linux") and code == errno.EINVAL:
            raise CacheRenameError(
                code, "The filesystem rejected exclusive cache creation (renameat2 EINVAL). "
                "In WSL, keep the project, temporary files, cache and edits on the Linux filesystem, "
                "or use Windows Python. Preserve any interrupted files."
            )
        raise OSError(code, os.strerror(code))


class _Directory:
    def __init__(self, path, fd, identity):
        self.path, self.fd, self.identity = path, fd, identity

    def _local(self, name):
        if not name or name in (".", "..") or any(ch in name for ch in "/\\:\0"):
            raise ValueError("Expected a direct cache child")
        return self.path / name if self.fd is None else name

    def names(self):
        return os.listdir(self.path if self.fd is None else self.fd)

    def stat(self, name):
        return _verify_kind(os.stat(self._local(name), dir_fd=self.fd, follow_symlinks=False))

    def read(self, name, limit, *, exact=False):
        try:
            info = self.stat(name)
        except FileNotFoundError:
            return None
        if not 0 < info.st_size <= limit or (exact and info.st_size != limit):
            raise ValueError("Unexpected cached length")
        with ExitStack() as stack:
            if os.name == "nt":
                _hold(stack, self.path / name)
                _canonical(self.path / name)
            fd = os.open(self._local(name), os.O_RDONLY | _FLAGS, dir_fd=self.fd)
            stream = stack.enter_context(os.fdopen(fd, "rb"))
            if _identity(_verify_kind(os.fstat(fd))) != _identity(info):
                raise ValueError("Cached file replaced before read")
            raw = stream.read(info.st_size + 1)
            after = self.stat(name)
            if (_identity(after) != _identity(info) or after.st_mtime_ns != info.st_mtime_ns
                    or after.st_size != info.st_size or len(raw) != info.st_size):
                raise ValueError("Cached file changed during read")
            return raw

    def publish(self, name, raw):
        target = self._local(name)
        temp = ".part-" + secrets.token_hex(16)
        local = self._local(temp)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _FLAGS
        fd = os.open(local, flags, 0o600, dir_fd=self.fd)
        with os.fdopen(fd, "wb") as output:
            original = _identity(_verify_kind(os.fstat(fd)))
            if output.write(raw) != len(raw):
                raise OSError("Incomplete cache write")
            output.flush()
            os.fsync(fd)
        before = self.stat(temp)
        if _identity(before) != original or before.st_size != len(raw):
            raise ValueError("Temporary cache object changed")
        # On any interruption retain the unexpected temporary file and fail
        # closed at next open. Never remove or replace an existing object.
        _rename_exclusive(local, target, self.fd)
        if _identity(self.stat(name)) != original:
            raise ValueError("Published cache object changed")


def _digest(data, algorithm):
    if algorithm == "sha256":
        return hashlib.sha256(data).hexdigest()
    h = hashlib.sha1(f"blob {len(data)}\0".encode("ascii"))
    h.update(data)
    return h.hexdigest()


def _record(name, item):
    if type(item) is not dict or type(item.get("size")) is not int:
        raise ValueError("Invalid inventory item")
    size = item["size"]
    limit = 16384 if name in _HEADERS else 1 << 20 if name in _LABELS else 21 * 256 * 256 + 16
    if not 0 < size <= limit:
        raise ValueError("Invalid pinned size")
    if name in _LABELS or (name not in _HEADERS and size >= 100_000):
        if (set(item) != {"size", "lfs"} or type(item["lfs"]) is not dict
                or set(item["lfs"]) != {"oid"}):
            raise ValueError("Expected an LFS reference")
        algorithm, oid, digits = "sha256", item["lfs"]["oid"], 64
    else:
        if set(item) != {"size", "oid"}:
            raise ValueError("Expected a Git blob reference")
        algorithm, oid, digits = "git-blob-sha1", item["oid"], 40
    if type(oid) is not str or len(oid) != digits or not re.fullmatch("[0-9a-f]+", oid):
        raise ValueError("Invalid object identifier")
    return size, algorithm, oid


class Cache:
    """One private root per pinned entry. Never share with the editor state."""

    def __init__(self, root: Path, key: str, revision: str):
        if (type(key) is not str or key not in PINS or key not in SPECS
                or type(revision) is not str or revision != REVISION):
            raise ValueError("Unsupported entry or revision")
        self.root = _absolute(root)
        self.key = key
        self._marker = f"ink-windows-cache-v1\n{revision}\n{key}\n".encode("ascii")
        self._lock = Lock()
        self._bound = None
        self._layout = None
        self._pending = {}
        self._counts = {k + "_" + s: 0 for k in ("page", "payload")
                        for s in ("hits", "hit_bytes", "fetches", "fetch_bytes")}
        h, w = SPECS[key][:2]
        self._grid = {f"layers.zarr/0.{y}.{x}" for y in range((h + 255) // 256)
                      for x in range((w + 255) // 256)}
        with _guard(self.root, create=True) as d:
            self._ids = {"": d.identity}
            fresh = not d.names()
            if fresh:
                d.publish(_MARKER, self._marker)
            if d.read(_MARKER, len(self._marker)) != self._marker:
                raise ValueError("Choose an empty directory or this entry's existing cache")
        for folder in _FOLDERS:
            with _guard(self.root / folder, create=fresh, parent_id=self._ids[""]) as d:
                self._ids[folder] = d.identity
        self._layout = self._audit()

    @contextmanager
    def _folder(self, sub):
        with _guard(self.root / sub, parent_id=self._ids[""] if sub else None) as d:
            if d.identity != self._ids[sub]:
                raise ValueError("Cache directory replaced")
            if self._layout is not None and set(d.names()) != self._layout[sub]:
                raise ValueError("Cache layout changed outside this session")
            yield d

    def _audit(self, records=None):
        allowed = _HEADERS | _LABELS | self._grid if records is None else records.keys()
        snapshot = {}
        for sub in ("", *_FOLDERS):
            with self._folder(sub) as d:
                snapshot[sub] = set(d.names())
                if not sub and not {_MARKER, *_FOLDERS} <= snapshot[sub]:
                    raise ValueError("Incomplete cache structure")
                for name in snapshot[sub]:
                    if not sub and name in _FOLDERS:
                        continue
                    rel = sub + "/" + name if sub else name
                    if rel == _MARKER:
                        if d.read(name, len(self._marker)) != self._marker:
                            raise ValueError("Cache identity mismatch")
                    elif rel in _PAGES.values():
                        if not 0 < d.stat(name).st_size <= _PAGE_LIMIT:
                            raise ValueError("Invalid cached catalog size")
                    elif rel not in allowed:
                        raise ValueError("Unexpected cache file, directory or unlisted chunk")
                    else:
                        length = d.stat(name).st_size
                        if records is not None and length != records[rel][0]:
                            raise ValueError("Cached size disagrees with pinned inventory")
        return snapshot

    def _account(self, family, hit, raw):
        prefix = family + "_"
        self._counts[prefix + ("hits" if hit else "fetches")] += 1
        self._counts[prefix + ("hit_bytes" if hit else "fetch_bytes")] += len(raw)
        return raw

    def stats(self):
        """Successful page and payload reads, excluding marker and filesystem overhead."""
        with self._lock:
            return self._counts.copy()

    def page(self, suffix, fetch):
        """Get one bounded page. Stage misses in memory until authenticated bind."""
        with self._lock:
            if self._bound is not None or type(suffix) is not str or suffix not in _PAGES:
                raise ValueError("Unexpected catalog request")
            if suffix in self._pending:
                return self._pending[suffix]
            with self._folder("") as d:
                raw = d.read(_PAGES[suffix], _PAGE_LIMIT)
            hit = raw is not None
            if not hit:
                if _PAGES[suffix] in self._layout[""]:
                    raise ValueError("Cached catalog disappeared during access")
                raw = fetch()
                if type(raw) is not bytes or not 0 < len(raw) <= _PAGE_LIMIT:
                    raise ValueError("Unexpected catalog response")
                self._pending[suffix] = raw
            return self._account("page", hit, raw)

    def bind(self, inventory):
        """Require the complete authenticated inventory, then publish pending pages."""
        with self._lock:
            if (self._bound is not None or type(inventory) is not dict
                    or not (_HEADERS | _LABELS) <= inventory.keys()
                    or not self._grid.intersection(inventory)
                    or not inventory.keys() <= (_HEADERS | _LABELS | self._grid)):
                raise ValueError("Expected complete pinned entry inventory")
            records, rows = {}, []
            for name in sorted(inventory):
                records[name] = _record(name, inventory[name])
                rows.append([self.key + "/" + name, *records[name]])
            canonical = json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode("ascii")
            if hashlib.sha256(canonical).hexdigest() != PINS[self.key]:
                raise ValueError("Entry manifest mismatch")
            self._audit(records)
            if self._pending:
                with self._folder("") as d:
                    for suffix, raw in self._pending.items():
                        d.publish(_PAGES[suffix], raw)
                        self._layout[""].add(_PAGES[suffix])
                self._pending.clear()
            self._bound = records

    def assert_absent(self, name):
        """Confirm an authenticated fill candidate also has no cache object."""
        with self._lock:
            if (self._bound is None or type(name) is not str or name not in self._grid
                    or name in self._bound):
                raise ValueError("Expected an unlisted in-grid chunk")
            with self._folder("layers.zarr") as d:
                try:
                    d.stat(name.split("/")[1])
                except FileNotFoundError:
                    return
                raise ValueError("Unexpected object in a pinned fill cell")

    def read(self, name, info, fetch):
        """Return verified bytes, fetching only a genuinely missing stored object."""
        with self._lock:
            if self._bound is None or type(name) is not str or name not in self._bound:
                raise ValueError("Object is not in the pinned inventory")
            record = self._bound[name]
            if _record(name, info) != record:
                raise ValueError("Object metadata changed after authentication")
            size, algorithm, oid = record
            sub, _, leaf = name.rpartition("/")
            with self._folder(sub) as d:
                raw = d.read(leaf, size, exact=True)
            hit = raw is not None
            if not hit:
                if leaf in self._layout[sub]:
                    raise ValueError("Cached payload disappeared during access")
                raw = fetch()
            if type(raw) is not bytes or len(raw) != size or _digest(raw, algorithm) != oid:
                raise ValueError("Pinned object content mismatch")
            if not hit:
                with self._folder(sub) as d:
                    d.publish(leaf, raw)
                    self._layout[sub].add(leaf)
            return self._account("payload", hit, raw)
