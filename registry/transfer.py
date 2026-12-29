"""Mirror reviewed Ansible archives to immutable OpenArtifact raw repositories.

The caller supplies the trusted registry origin, auth headers, requirements SHA-256
and independently committed SHA256SUMS digest. No discovery, repacking or fallback.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

_SHA = re.compile(r"[0-9a-f]{64}")
_LINE = re.compile(
    r"([0-9a-f]{64})  (([a-z][a-z0-9_]*)-([a-z][a-z0-9_]*)-"
    r"([0-9]+\.[0-9]+\.[0-9]+)\.tar\.gz)"
)
_MANIFEST_LIMIT = 64 * 1024
_ARCHIVE_LIMIT = 64 * 1024 * 1024


@dataclass(frozen=True)
class _Artifact:
    name: str
    path: str
    digest: str
    limit: int = _ARCHIVE_LIMIT

    def verify(self, data: bytes) -> bytes:
        if not 0 < len(data) <= self.limit or hashlib.sha256(data).hexdigest() != self.digest:
            raise ValueError(f"size or digest mismatch for {self.name}")
        return data

    def read(self, directory: Path) -> bytes:
        path = directory / self.name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"missing regular file {self.name}")
        with path.open("rb") as file:
            return self.verify(file.read(self.limit + 1))


def _manifest(lock: str, manifest_sha: str) -> _Artifact:
    if not _SHA.fullmatch(lock) or not _SHA.fullmatch(manifest_sha):
        raise ValueError("expected two full lowercase SHA-256 digests")
    return _Artifact(
        "SHA256SUMS", f"/repos/raw/ansible-approved/locks/{lock}/SHA256SUMS",
        manifest_sha, _MANIFEST_LIMIT,
    )


def _archives(data: bytes, first_party: str) -> list[_Artifact]:
    if not re.fullmatch("[a-z][a-z0-9_]*", first_party):
        raise ValueError("invalid first-party namespace")
    artifacts = []
    seen = set()
    for line in data.decode("ascii").splitlines():
        match = _LINE.fullmatch(line)
        if not match:
            raise ValueError("invalid SHA256SUMS entry")
        digest, name, namespace, collection, version = match.groups()
        if (namespace, collection) in seen or len(name) > 255:
            raise ValueError("duplicate collection or oversized filename")
        seen.add((namespace, collection))
        repo = "ansible-firstparty" if namespace == first_party else "ansible-approved"
        path = f"/repos/raw/{repo}/collections/{namespace}/{collection}/{version}/{name}"
        artifacts.append(_Artifact(name, path, digest))
    if not artifacts:
        raise ValueError("empty collection set")
    return artifacts


def _check_set(directory: Path, archives: list[_Artifact], *, source: bool) -> None:
    expected = {item.name for item in archives}
    if source:
        expected.add("SHA256SUMS")
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("expected a regular archive directory")
    if expected != {path.name for path in directory.iterdir()}:
        raise ValueError("archive directory differs from the manifest")
    for item in archives:
        item.read(directory)


def _connection(base: str) -> HTTPConnection:
    url = urlsplit(base)
    if not url.hostname or url.username is not None or url.path not in ("", "/") or url.query or url.fragment:
        raise ValueError("expected a registry origin")
    if url.scheme == "https":
        return HTTPSConnection(url.hostname, url.port, timeout=30)
    if re.fullmatch(r"http://(?:127\.0\.0\.1:[0-9]+|registry:8080)/?", base):
        return HTTPConnection(url.hostname, url.port, timeout=30)
    raise ValueError("expected HTTPS or a test registry")


def _request(base: str, headers: dict[str, str], item: _Artifact, data: bytes | None = None) -> bytes:
    # A direct connection never forwards credentials through a redirect or environment proxy.
    method = "GET" if data is None else "PUT"
    conn = _connection(base)
    try:
        conn.request(method, item.path, body=data, headers=headers)
        with conn.getresponse() as response:
            if data is None and response.status == 200:
                return item.verify(response.read(item.limit + 1))
            if data is not None and response.status in (201, 409):
                return b""  # Always verify the stored bytes independently, even on replay.
            raise RuntimeError(f"{method} {item.name} returned HTTP {response.status}")
    except (HTTPException, OSError, ValueError) as exc:
        raise RuntimeError(f"{method} {item.name} failed ({type(exc).__name__})") from None
    finally:
        conn.close()


def publish(base: str, headers: dict[str, str], source: Path, lock: str, manifest_sha: str, *, first_party: str) -> None:
    """Validate before writing. Publish the completion marker only after every readback."""
    manifest = _manifest(lock, manifest_sha)
    archives = _archives(manifest.read(source), first_party)
    _check_set(source, archives, source=True)
    for item in [*archives, manifest]:
        _request(base, headers, item, item.read(source))
        _request(base, headers, item)


def fetch(base: str, headers: dict[str, str], destination: Path, lock: str, manifest_sha: str, *, first_party: str) -> None:
    """Atomically install a new directory of archives, or verify an identical existing one."""
    manifest = _manifest(lock, manifest_sha)
    archives = _archives(_request(base, headers, manifest), first_party)
    if destination.is_symlink() or (destination.exists() and any(destination.iterdir())):
        _check_set(destination, archives, source=False)
        return
    with TemporaryDirectory(dir=destination.parent) as scratch:
        stage = Path(scratch) / "archives"
        stage.mkdir(mode=0o700)
        for item in archives:
            (stage / item.name).write_bytes(_request(base, headers, item))
        stage.rename(destination)
