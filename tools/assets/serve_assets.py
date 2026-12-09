#!/usr/bin/env python3
"""Serve the game's downloadable RES bundles as the CDN the client pulls from.

The client's FileUpdateHelper downloads, from `mServerUrl` (default
http://liuqinglin.cdn-doodlemobile.com/MMO_UNITY4):

    {mServerUrl}/RES_{ver:03d}/UpdateFileList_1.info   # manifest
    {mServerUrl}/RES_{ver:03d}/{key}                   # one file per line

Manifest line format (FileUpdateHelper.ReadFileListToDic -> UpdateFileInfo(
array[1], array[2])):  key,MD5HASH,size
where `key` is the file's path relative to the RES root (used both as the
download URL path and the local save path), `MD5HASH` is the upper-case hex
MD5 of the file (compared against the local copy) and `size` its byte length.

So point the client's CDN hostname at this server (hosts -> 127.0.0.1) and
serve a directory tree of bundles here. The manifest is generated on the fly
from the directory contents.

Usage:
    python3 tools/assets/serve_assets.py --root assets/RES_235 --port 8080
    python3 tools/assets/serve_assets.py --root assets/RES_235 --write-manifest
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

DATA_VERSION = os.environ.get("ATG_DATA_VERSION", "235")
# URL path prefix the client uses: /MMO_UNITY4/RES_235/...
URL_PREFIX = "/MMO_UNITY4/RES_%03d" % int(DATA_VERSION)
MANIFEST_NAME = "UpdateFileList_1.info"


def build_manifest(root: str) -> bytes:
    """Walk `root` and emit `key,MD5HEX,size` lines (sorted, stable)."""
    lines = []
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            full = os.path.join(dirpath, name)
            key = os.path.relpath(full, root).replace(os.sep, "/")
            with open(full, "rb") as fh:
                digest = hashlib.md5(fh.read()).hexdigest().upper()
            lines.append("%s,%s,%d" % (key, digest, os.path.getsize(full)))
    lines.sort()
    return ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")


def make_handler(root: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # quieter, one line per request
            sys.stderr.write("[assets] %s - %s\n" % (self.address_string(), fmt % args))

        def _send(self, code, body: bytes, ctype="application/octet-stream"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Accept-Ranges", "none")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            path = unquote(self.path.split("?", 1)[0])
            if not path.startswith(URL_PREFIX):
                self._send(404, b"not found", "text/plain")
                return
            rel = path[len(URL_PREFIX):].lstrip("/")
            if rel == MANIFEST_NAME:
                self._send(200, build_manifest(root), "text/plain")
                return
            if rel == "Version.info":
                self._send(200, str(int(DATA_VERSION)).encode(), "text/plain")
                return
            full = os.path.realpath(os.path.join(root, rel))
            if not full.startswith(os.path.realpath(root)) or not os.path.isfile(full):
                self._send(404, b"not found", "text/plain")
                return
            with open(full, "rb") as fh:
                data = fh.read()
            self._send(200, data)

    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="assets/RES_%03d" % int(DATA_VERSION))
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args(argv)

    if not os.path.isdir(args.root):
        print("[assets] root not found: %s" % args.root, file=sys.stderr)
        return 1

    if args.write_manifest:
        out = os.path.join(args.root, MANIFEST_NAME)
        with open(out, "wb") as fh:
            fh.write(build_manifest(args.root))
        print("[assets] wrote %s" % out)
        return 0

    httpd = ThreadingHTTPServer((args.host, args.port), make_handler(args.root))
    n = sum(len(f) for _, _, f in os.walk(args.root))
    print("[assets] serving %d files from %s" % (n, args.root))
    print("[assets] %s/ -> http://%s:%d%s/" % (URL_PREFIX, args.host, args.port, URL_PREFIX))
    httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
