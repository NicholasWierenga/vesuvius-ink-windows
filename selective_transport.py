"""Anonymous HTTPS reads for one fixed dataset revision. No URL configuration."""

import http.client
import re
import ssl
from urllib.parse import quote, urlsplit

import full_source
from selective_catalog import PAGE_LIMIT, SUFFIXES

_HOST = "huggingface.co"
_BRIDGE = "us.aws.cdn.hf.co"
_REPO = "vincentl065/herculaneum-ink-labels"
_REV = full_source.REVISION
_TREE = f"/api/datasets/{_REPO}/tree/{_REV}/"
_RESOLVE = f"/datasets/{_REPO}/resolve/{_REV}/"
_CACHE = f"/api/resolve-cache/datasets/{_REPO}/{_REV}/"
_FIXED = {"labels/origin_label.png", "labels/style_A.png"} | full_source._HEADERS


def _require(ok):
    if not ok:
        raise ValueError("Unexpected response for the pinned source")


def _connect(host):
    # Direct TLS, no environment proxy, cookie jar, netrc, hub client or key log.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    return http.client.HTTPSConnection(host, timeout=20, context=context)


def _one(headers, name):
    fields = headers.get_all(name, [])
    _require(len(fields) <= 1)
    return fields[0] if fields else None


def _eligible(key, name):
    _require(type(key) is str and key in full_source.PINS and key in full_source.SPECS)
    _require(type(name) is str)
    if name in _FIXED:
        return
    m = re.fullmatch(r"layers\.zarr/0\.(0|[1-9][0-9]?)\.(0|[1-9][0-9]?)", name)
    h, w = full_source.SPECS[key][:2]
    _require(m and int(m[1]) * 256 < h and int(m[2]) * 256 < w)


def _location(location, path, lfs, xet_id=None):
    # Only the pinned origin may issue a redirect. Never print or save its URL.
    _require(location and len(location) <= 16384 and "\\" not in location
             and "#" not in location and all(33 <= ord(x) <= 126 for x in location))
    if location.startswith("/"):
        _require(not location.startswith("//"))
        location = "https://" + _HOST + location
    parts = urlsplit(location)
    _require(parts.scheme == "https" and parts.netloc in (_HOST, _BRIDGE))
    if parts.netloc == _HOST:
        _require(not lfs and parts.path == _CACHE + quote(path, safe=""))
    else:
        _require(lfs and parts.query and re.fullmatch(
            r"/xet-bridge-us/[0-9a-f]{24}/[0-9a-f]{64}", parts.path))
        _require(parts.path.rsplit("/", 1)[-1] == xet_id)
    return parts.netloc, parts.path + ("?" + parts.query if parts.query else "")


def _body(response, limit, exact):
    h = response.headers
    _require(response.status == 200 and _one(h, "Content-Range") is None)
    _require(_one(h, "Content-Encoding") in (None, "identity"))
    transfer = _one(h, "Transfer-Encoding")
    length = _one(h, "Content-Length")
    _require(transfer in (None, "chunked") and not (transfer and length is not None))
    if length is not None:
        _require(re.fullmatch(r"[1-9][0-9]{0,7}", length) and int(length) <= limit)
        _require(not exact or int(length) == limit)
    data = response.read(limit + 1)
    _require(0 < len(data) <= limit and (not exact or len(data) == limit))
    _require(length is None or len(data) == int(length))
    return data


def _redirect(headers, path, lfs, size, oid):
    # The authenticated inventory already supplies this object's identity.
    # Bind the pinned origin's handoff to that same object before connecting.
    _require(_one(headers, "X-Repo-Commit") == _REV)
    _require(_one(headers, "X-Linked-Size") == str(size))
    _require(_one(headers, "X-Linked-ETag") in (oid, '"' + oid + '"'))
    return _location(_one(headers, "Location"), path, lfs, _one(headers, "X-Xet-Hash"))


def _request(target, limit, *, path=None, lfs=False, oid=None):
    host = _HOST
    try:
        for hop in range(2):
            conn = _connect(host)
            try:
                conn.request("GET", target, headers={
                    "Accept-Encoding": "identity", "User-Agent": "InkWindows/1",
                    "Connection": "close"})
                response = conn.getresponse()
                h = response.headers
                commit = _one(h, "X-Repo-Commit")
                _require(commit in (None, _REV))
                if path is None:
                    _require(_one(h, "Link") is None)
                elif hop == 0:
                    _require(commit == _REV)
                    if response.status == (302 if lfs else 307):
                        host, target = _redirect(h, path, lfs, limit, oid)
                        continue
                return _body(response, limit, path is not None)
            finally:
                conn.close()
    except (OSError, http.client.HTTPException, ValueError, OverflowError):
        raise OSError("Pinned download failed. Check access or retry this view.") from None
    raise OSError("Unexpected upstream redirect")


class PinnedHF:
    """Read only approved names. The caller authenticates the listing before read."""

    def page(self, key, suffix):
        _require(type(key) is str and key in full_source.PINS and key in full_source.SPECS)
        _require(type(suffix) is str and suffix in SUFFIXES)
        return _request(_TREE + key + ("/" + suffix if suffix else ""), PAGE_LIMIT)

    def read(self, key, name, info):
        _eligible(key, name)
        size = info["size"]
        _require(type(size) is int and 0 < size <= 21 * 256 * 256 + 16)
        path = key + "/" + name
        lfs = "lfs" in info
        oid = info.get("lfs", info)["oid"]
        _require(type(oid) is str and re.fullmatch(r"[0-9a-f]{64}" if lfs else r"[0-9a-f]{40}", oid))
        return _request(_RESOLVE + path, size, path=path, lfs=lfs, oid=oid)
