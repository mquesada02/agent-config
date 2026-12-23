#!/usr/bin/env python3
"""Fills <workspace>/.npm-cache with stand-in `@playwright/test` and `vitest` packages and sets npm to offline.

`vitest` is the development dependency of the fixture, so the install of the run has to resolve it too.

Usage: seed_npm_cache.py <workspace>. It serves the packages from a registry on 127.0.0.1 while
npm installs them once in a temporary folder, so that the later install of the run needs no network.
"""
import base64
import hashlib
import http.server
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.parse

VERSIONS = {"@playwright/test": "1.50.0", "vitest": "2.0.0"}


def manifest(name):
    return {"name": name, "version": VERSIONS[name]}


def tarball(name):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        data = json.dumps(manifest(name)).encode()
        info = tarfile.TarInfo("package/package.json")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


BLOBS = {name: tarball(name) for name in VERSIONS}


class Registry(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = urllib.parse.unquote(self.path).lstrip("/")
        name = path.removesuffix(".tgz")
        if name not in BLOBS:
            self.send_error(404)
            return
        if path.endswith(".tgz"):
            body = BLOBS[name]
        else:
            digest = base64.b64encode(hashlib.sha512(BLOBS[name]).digest()).decode()
            dist = {"tarball": f"http://127.0.0.1:{self.server.server_port}/{name}.tgz",
                    "integrity": "sha512-" + digest}
            version = VERSIONS[name]
            body = json.dumps({"name": name, "dist-tags": {"latest": version},
                               "versions": {version: {**manifest(name), "dist": dist}}}).encode()
        self.send_response(200)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main():
    workspace = os.path.abspath(sys.argv[1])
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Registry)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    npmrc = (f"registry=http://127.0.0.1:{server.server_port}/\n"
             f"cache={workspace}/.npm-cache\n")
    try:
        with tempfile.TemporaryDirectory() as seed:
            for name, text in (("package.json", "{}"), (".npmrc", npmrc)):
                with open(os.path.join(seed, name), "w", encoding="utf-8") as handle:
                    handle.write(text)
            subprocess.run(["npm", "install", "--save-dev", *VERSIONS], cwd=seed, check=True, capture_output=True)
    finally:
        server.shutdown()
        server.server_close()
    with open(os.path.join(workspace, ".npmrc"), "w", encoding="utf-8") as handle:
        handle.write(npmrc + "offline=true\n")


if __name__ == "__main__":
    main()
