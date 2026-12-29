"""Run an isolated, self-cleaning registry check from a host or devcontainer."""

import os
import secrets
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    project = "oa-check-" + secrets.token_hex(8)
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG"}}
    for name in ("TEST_DB_PASSWORD", "TEST_KEY", "TEST_HMAC"):
        env[name] = secrets.token_hex(32)

    def compose(*args: str) -> None:
        subprocess.run(
            ["docker", "compose", "--project-name", project, "--file", "compose.yaml", *args],
            cwd=ROOT, env=env, check=True, timeout=180,
        )

    def client(*args: str) -> None:
        compose("exec", "-T", "client", "python", "-B", *args)

    try:
        compose("up", "-d", "client")
        for script in ("seed.py", "provision.py", "exercise.py", "transfer.py"):
            compose("cp", script, "client:/tmp/" + script)
        client("/tmp/seed.py")
        compose("up", "-d", "--wait", "--wait-timeout", "100", "db", "registry")
        client("/tmp/exercise.py", "publish")
        compose("up", "-d", "--force-recreate", "--wait", "--wait-timeout", "100", "db", "registry")
        client("/tmp/exercise.py", "fetch")
    finally:
        compose("down", "--volumes", "--timeout", "10")


if __name__ == "__main__":
    main()
