#!/usr/bin/env python3
"""Optional local cache in front of https://deb.debian.org for repeated builds.

Use it when the network only allows HTTPS, or to avoid downloading twice:
    scripts/apt-cache-proxy.py &
    export NEX_MIRROR=http://127.0.0.1:3142/debian
    export NEX_SECURITY_MIRROR=http://127.0.0.1:3142/debian-security
It listens on localhost only. APT still verifies every signature and hash.
"""
import http.server
import os
import re
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

CACHE = Path(__file__).resolve().parent.parent / "build" / "apt-cache"
UPSTREAM = "https://deb.debian.org"
locks, guard = {}, threading.Lock()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        path = self.path
        if not re.fullmatch(r"/debian(-security)?/[\w./+~%:=-]+", path) or ".." in path:
            return self.send_error(404)
        file = CACHE / path.lstrip("/")
        fixed = path.endswith(".deb") or "/by-hash/" in path  # never changes under this name
        with guard:
            lock = locks.setdefault(path, threading.Lock())
        with lock:
            if not (fixed and file.is_file()):
                err = self.fetch(path, file)
                if err:
                    return self.send_error(err)
            f = open(file, "rb")
        with f:
            self.send_response(200)
            self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
            self.end_headers()
            if not head:
                shutil.copyfileobj(f, self.wfile)

    @staticmethod
    def fetch(path, file):
        file.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(4):
            fd, tmp = tempfile.mkstemp(dir=file.parent)
            try:
                with os.fdopen(fd, "wb") as out, urllib.request.urlopen(UPSTREAM + path, timeout=90) as r:
                    shutil.copyfileobj(r, out)
                    size = r.headers.get("Content-Length")
                    if size and out.tell() != int(size):
                        raise OSError("short read")
                os.replace(tmp, file)
                return None
            except urllib.error.HTTPError as e:
                os.unlink(tmp)
                if e.code in (403, 404):
                    return e.code
            except OSError as e:
                os.unlink(tmp)
                print(f"retry {attempt + 1}: {path}: {e}", file=sys.stderr, flush=True)
        return 502


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("127.0.0.1", 3142), Handler).serve_forever()
