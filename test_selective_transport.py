"""Network-free tests of the two approved anonymous redirect forms."""

import hashlib
from email.message import Message
from unittest import TestCase, main
from unittest.mock import patch
from urllib.parse import quote

import selective_transport as remote
from full_source import REVISION


KEY = "PHerc0139/w035/w035v"
LFS = "labels/origin_label.png"
GIT = "layers.zarr/.zarray"
DATA = b"sample"
LFS_ID = hashlib.sha256(DATA).hexdigest()
GIT_ID = hashlib.sha1(b"blob 6\0" + DATA).hexdigest()
ROUTE = "b" * 64
PRIVATE = "TEST_QUERY_NEVER_PRINT"
HF = "huggingface.co"
CDN = "us.aws.cdn.hf.co"
BRIDGE = "https://" + CDN + "/xet-bridge-us/" + "a" * 24 + "/" + ROUTE + "?" + PRIVATE
CACHE = remote._CACHE + quote(KEY + "/" + GIT, safe="") + "?etag=" + GIT_ID


class Response:
    def __init__(self, status=200, data=DATA, **headers):
        self.status = status
        self.headers = Message()
        self.data = data
        for k, v in headers.items():
            self.headers[k.replace("_", "-")] = v

    def read(self, cap):
        return self.data[:cap]


def handoff(lfs=True):
    r = Response(302 if lfs else 307, b"", Location=BRIDGE if lfs else CACHE,
                 X_Repo_Commit=REVISION, X_Linked_Size="6",
                 X_Linked_ETag='"' + (LFS_ID if lfs else GIT_ID) + '"')
    if lfs:
        r.headers["X-Xet-Hash"] = ROUTE
    return r


class Transport(TestCase):
    def setUp(self):
        self.requests = []
        self.responses = []
        self.api = remote.PinnedHF()
        outer = self

        class Local:
            def __init__(self, host):
                self.host = host

            def request(self, method, target, *, headers):
                outer.assertEqual(method, "GET")
                outer.assertEqual(set(headers), {"Accept-Encoding", "User-Agent", "Connection"})
                outer.assertEqual(headers["Accept-Encoding"], "identity")
                outer.requests.append((self.host, target))

            def getresponse(self):
                value = outer.responses.pop(0)
                if isinstance(value, Exception):
                    raise value
                return value

            def close(self):
                pass

        self.enterContext(patch.object(remote, "_connect", Local))

    def fetch(self, *responses, lfs=True):
        self.requests.clear()
        self.responses = list(responses)
        obj = {"lfs": {"oid": LFS_ID}} if lfs else {"oid": GIT_ID}
        return self.api.read(KEY, LFS if lfs else GIT, {"size": len(DATA), **obj})

    def test_exact_quoted_git_path_and_cdn(self):
        for lfs, name, host, target in ((False, GIT, HF, CACHE), (True, LFS, CDN, BRIDGE.split(CDN)[1])):
            self.assertEqual(self.fetch(handoff(lfs), Response(), lfs=lfs), DATA)
            self.assertEqual(self.requests, [(HF, remote._RESOLVE + KEY + "/" + name), (host, target)])

    def test_untrusted_route_or_linkage_refused_before_forwarding(self):
        for lfs in (True, False):
            urls = ([BRIDGE.replace(CDN, "other." + CDN), BRIDGE.replace(CDN, CDN + ".example"),
                     BRIDGE.replace(CDN, "user@" + CDN), BRIDGE.replace(CDN, CDN + ":8443"),
                     BRIDGE.replace(ROUTE, "d"*64), BRIDGE.replace("https:", "http:"),
                     BRIDGE.split("?")[0], BRIDGE + "#x", CACHE] if lfs else
                    [CACHE.replace(REVISION, "main"), CACHE.replace("%2F", "%252F"),
                     CACHE.replace(".zarray", ".zattrs"), "//" + HF + CACHE, BRIDGE])
            headers = {"X-Linked-Size": "7", "X-Repo-Commit": "main",
                       "X-Linked-ETag": "0"*40, "Location": None}
            if lfs:
                headers["X-Xet-Hash"] = "0"*64
            for field, value in [*headers.items(), *(("Location", u) for u in urls)]:
                msg = handoff(lfs)
                del msg.headers[field]
                if value is not None:
                    msg.headers[field] = value
                with self.assertRaises(OSError):
                    self.fetch(msg, lfs=lfs)
                self.assertEqual(len(self.requests), 1)

    def test_no_redirect_chains_or_sensitive_errors(self):
        for end in (handoff(), TimeoutError(PRIVATE), Response(data=DATA[:-1]),
                    Response(data=DATA+b"x"), Response(Content_Range="bytes 0-5/6"),
                    Response(Content_Encoding="gzip"), Response(status=404)):
            with self.assertRaises(OSError) as e:
                self.fetch(handoff(), end)
            self.assertNotIn(PRIVATE, str(e.exception))
            self.assertEqual(len(self.requests), 2)

    def test_no_catalog_redirect_or_pagination(self):
        for r in (handoff(), Response(Link="next"), Response(X_Repo_Commit="main"),
                  Response(data=b"x" * (remote.PAGE_LIMIT + 1))):
            self.responses = [r]
            with self.assertRaises(OSError):
                self.api.page(KEY, "")
        for bad in ("../layers.zarr", "/labels", "?page=2"):
            with self.assertRaises(ValueError):
                self.api.page(KEY, bad)
        self.assertEqual(len(self.requests), 4)


if __name__ == "__main__":
    main()
