"""Disposable HTTP contract test for the optional seed service and registry proxy."""

import hashlib
import io
import json
import sys
import tarfile
from http.client import HTTPConnection
from pathlib import Path

from provision import _post

ROOT = Path("/seed")
CURRENT = ROOT / "current"
VERSION = "1.0.0"
DEMO = {"base": {}, "tool": {"demo.base": ">=1.0.0"}}
PROXY = "/repos/demo-proxy"


def prepare() -> None:
    stage = ROOT / "next"
    stage.mkdir()
    lines = []
    for name, dependencies in DEMO.items():
        archive = stage / f"demo-{name}-{VERSION}.tar.gz"
        manifest = json.dumps({"collection_info": {
            "namespace": "demo", "name": name, "version": VERSION, "dependencies": dependencies,
        }}).encode()
        with tarfile.open(archive, "w:gz") as stream:
            entry = tarfile.TarInfo("MANIFEST.json")
            entry.size = len(manifest)
            stream.addfile(entry, io.BytesIO(manifest))
            link = tarfile.TarInfo("opaque")
            link.type = tarfile.SYMTYPE
            link.linkname = entry.name
            stream.addfile(link)
        lines.append(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n")
    (stage / "SHA256SUMS").write_text("".join(lines), encoding="ascii")
    stage.rename(CURRENT)


def request(method: str, path: str, status: int) -> bytes:
    via_proxy = path.startswith(PROXY + "/")
    conn = HTTPConnection("registry" if via_proxy else "seed", 8080 if via_proxy else 8182, timeout=10)
    try:
        conn.request(method, path)
        with conn.getresponse() as response:
            if response.status != status:
                raise RuntimeError(f"{method} {path} returned HTTP {response.status}, expected {status}")
            return response.read()
    finally:
        conn.close()


def provision() -> None:
    headers = {"Content-Type": "application/json"}
    password = Path("/run/test/admin-password").read_text(encoding="ascii").strip()
    _post(headers, "auth/login", {"username": "admin", "password": password}, 200)
    try:
        _post(headers, "repositories", {
            "name": "demo-proxy", "format": "ansible", "repo_type": "proxy",
            "public": True, "presign_downloads": False, "upstream_url": "http://seed:8182",
        })
    finally:
        _post(headers, "auth/logout", {}, 204)


def verify(prefix: str) -> None:
    for name, dependencies in DEMO.items():
        versions = f"{prefix}/api/v3/collections/demo/{name}/versions/"
        listing = json.loads(request("GET", versions + "?limit=100", 200))
        if [v["version"] for v in listing["data"]] != [VERSION]:
            raise ValueError("unexpected version list")
        detail = json.loads(request("GET", versions + VERSION + "/", 200))
        if (detail["metadata"]["dependencies"] or {}) != dependencies:
            raise ValueError("dependency mapping lost")
        filename = f"demo-{name}-{VERSION}.tar.gz"
        path = prefix + "/api/v3/artifacts/collections/" + filename
        origin = "http://registry:8080" if prefix else "http://seed:8182"
        if detail["download_url"] != origin + path:
            raise ValueError("unexpected download origin")
        expected = (CURRENT / filename).read_bytes()
        if detail["artifact"]["sha256"] != hashlib.sha256(expected).hexdigest():
            raise ValueError("unexpected checksum")
        if request("GET", path, 200) != expected:
            raise ValueError("archive bytes changed")


if __name__ == "__main__":
    request("GET", "/health", 200)
    if sys.argv[1] == "empty":
        prepare()
        request("GET", "/api/v3/collections/demo/tool/versions/", 404)
    else:
        for path in ("/", "/SHA256SUMS", "/api/v3/collections/demo/tool/versions/9.0.0/"):
            request("GET", path, 404)
        for method in ("POST", "PUT", "DELETE"):
            request(method, f"/api/v3/artifacts/collections/demo-tool-{VERSION}.tar.gz", 405)
        verify("")
        if sys.argv[1] == "setup":
            provision()
        verify(PROXY)
