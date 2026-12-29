"""Exercise the actual HTTP API with generated data and disposable identities."""

import hashlib
import json
import os
import secrets
import sys
from http.client import HTTPConnection
from pathlib import Path

from provision import provision
from transfer import fetch, publish

BASE = "http://registry:8080"
SOURCE = Path("/tmp/inputs")
READER = Path("/tmp/reader")


def require_status(method: str, path: str, headers: dict[str, str], allowed: tuple[int, ...]) -> None:
    conn = HTTPConnection("registry", 8080, timeout=15)
    try:
        conn.request(method, path, body=b"conflict" if method == "PUT" else None, headers=headers)
        with conn.getresponse() as response:
            if response.status not in allowed:
                raise RuntimeError(f"{method} expected {allowed}, received {response.status}")
    finally:
        conn.close()


def seed() -> None:
    SOURCE.mkdir()
    lines = []
    for namespace in ("example", "community"):
        name = f"{namespace}-demo-1.0.0.tar.gz"
        payload = secrets.token_bytes(8192)
        (SOURCE / name).write_bytes(payload)
        lines.append(f"{hashlib.sha256(payload).hexdigest()}  {name}\n")
    (SOURCE / "SHA256SUMS").write_text("".join(lines), encoding="ascii")


def exercise() -> None:
    os.umask(0o077)
    writing = sys.argv[1] == "publish"
    if writing:
        seed()
    manifest = hashlib.sha256((SOURCE / "SHA256SUMS").read_bytes()).hexdigest()
    lock = hashlib.sha256(b"synthetic requirements").hexdigest()
    if writing:
        publisher, reader = provision()
        for _ in range(2):
            publish(BASE, publisher, SOURCE, lock, manifest, first_party="example")
        marker = f"/repos/raw/ansible-approved/locks/{lock}/SHA256SUMS"
        require_status("GET", marker, {}, (401, 403, 404))
        require_status("PUT", marker + ".new", {}, (401, 403))
        require_status("PUT", marker + ".new", reader, (401, 403))
        require_status("PUT", marker, publisher, (409,))
        require_status("GET", marker + ".missing", reader, (404,))
        READER.write_text(json.dumps(reader), encoding="utf-8")
        print("Publish, replay, independent reader, missing artifact and overwrite checks passed")
    else:
        reader = json.loads(READER.read_text(encoding="utf-8"))
        READER.unlink()
        destination = Path("/tmp/recovered")
        wrong = ("0" if manifest[0] != "0" else "1") + manifest[1:]
        try:
            fetch(BASE, reader, destination, lock, wrong, first_party="example")
        except RuntimeError as exc:
            if "SHA256SUMS failed (ValueError)" not in str(exc) or destination.exists():
                raise
        else:
            raise RuntimeError("reader accepted the wrong manifest digest")
        fetch(BASE, reader, destination, lock, manifest, first_party="example")
        fetch(BASE, reader, destination, lock, manifest, first_party="example")
        print("Fresh retrieval and repeat verification passed after database and registry recreation")


if __name__ == "__main__":
    exercise()
