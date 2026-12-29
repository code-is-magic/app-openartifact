"""Test-only secret preparation and leak checks. Runs inside the disposable client."""

import os
import secrets
import string
import sys
from pathlib import Path

ROOT = Path("/run/registry")
DB = Path("/run/db/db_password")
ADMIN = Path("/run/test/admin-password")
KEY = ROOT / "registry_storage_key"


def put(path: Path, value: bytes, uid: int) -> None:
    with path.open("xb") as stream:
        stream.write(value)
    os.chown(path, uid, uid)
    path.chmod(0o400)


def generate() -> bytes:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(64)).encode("ascii")


def main() -> None:
    os.umask(0o077)
    match sys.argv[1]:
        case "seed":
            put(DB, generate(), 999)
            put(ROOT / "registry_db_password", DB.read_bytes(), 10001)
            put(ROOT / "registry_admin_password", ADMIN.read_bytes(), 10001)
            put(ROOT / "registry_auth_hmac", generate(), 10001)
        case "malformed":
            put(KEY, generate()[:16], 10001)
        case "permissions":
            KEY.unlink()
            put(KEY, generate(), 10001)
            KEY.chmod(0o444)
        case "secure":
            KEY.chmod(0o400)
        case "audit":
            data = sys.stdin.buffer.read()
            if not data or any(path.read_bytes() in data for path in ROOT.iterdir()):
                raise RuntimeError("missing evidence or credential in output")
        case _:
            raise ValueError("unknown test step")


if __name__ == "__main__":
    main()
