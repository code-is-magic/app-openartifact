"""First boot only, inside an isolated disposable Docker volume."""

import os
import secrets
from pathlib import Path

os.umask(0o077)
path = Path("/run/test/admin-password")
with path.open("x") as stream:
    stream.write(secrets.token_hex(32))
os.chown(path, 10001, 10001)
