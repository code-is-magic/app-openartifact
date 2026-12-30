"""Run an isolated, self-cleaning registry check from a host or devcontainer."""

import argparse
import os
import secrets
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", action="store_true", help="check the mounted-file image")
    mounted = parser.parse_args().image
    project = "oa-check-" + secrets.token_hex(8)
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG"}}
    for name in ("TEST_DB_PASSWORD", "TEST_KEY", "TEST_HMAC"):
        env[name] = secrets.token_hex(32)

    def docker(*args: str, data: bytes | None = None, probe: bool = False) -> bytes:
        result = subprocess.run(
            ["docker", *args], cwd=ROOT, env=env, input=data, timeout=180,
            capture_output=True, check=False,
        )
        if probe:
            if result.returncode != 1 or b"launcher refused:" not in result.stderr + result.stdout:
                raise RuntimeError("launcher did not reject invalid input")
        elif result.returncode:
            raise RuntimeError(f"docker {args[0]} {args[-1]} failed ({result.returncode})")
        return result.stdout + result.stderr

    flags = ["compose", "--project-name", project, "--file", "compose.yaml"]
    supplied = os.environ.get("IMAGE") if mounted else None
    if mounted:
        flags.extend(["--file", "file-input.yaml"])
        env["LAUNCH_IMAGE"] = supplied or project + ":test"
        if not supplied:
            docker("build", "--tag", env["LAUNCH_IMAGE"], "launcher")
        docker("image", "inspect", "--", env["LAUNCH_IMAGE"])

    def compose(*args: str) -> bytes:
        return docker(*flags, *args)

    def client(*args: str, data: bytes | None = None) -> None:
        docker(*flags, "exec", "-T", "client", "python", "-B", *args, data=data)

    def audit() -> None:
        ids = compose("ps", "-q", "registry", "db").decode().split()
        if len(ids) != 2:
            raise RuntimeError("expected two running services")
        config = docker("inspect", "--format", "{{json .Config}}", *ids)
        client("/tmp/files.py", "audit", data=config + compose("logs", "registry", "db"))

    def rejected(*options: str) -> None:
        captured = docker(*flags, "run", "--rm", "--no-deps", "-T", *options, "registry", probe=True)
        client("/tmp/files.py", "audit", data=captured)

    print(f"Checking {project}", flush=True)
    try:
        compose("up", "-d", "client")
        for script in ("seed.py", "provision.py", "exercise.py", "transfer.py", "files.py"):
            compose("cp", script, "client:/tmp/" + script)
        client("/tmp/seed.py")
        if mounted:
            for case in ("seed", "malformed", "permissions"):
                client("/tmp/files.py", case)
                rejected()
            client("/tmp/files.py", "secure")
            rejected("-e", "DB_PASSWORD=")
            rejected("-e", "OPENARTIFACT_BOOTSTRAP_ADMIN_TOKEN_FILE=")
            for value in ("false", "", "TRUE"):
                rejected("-e", "OPENARTIFACT_ALLOW_PRIVATE_UPSTREAMS=" + value)
            compose("cp", "seed_check.py", "client:/tmp/seed_check.py")
            compose("up", "-d", "--wait", "seed")
            client("/tmp/seed_check.py", "empty")
            compose("up", "-d", "--force-recreate", "--wait", "seed")
            print("Rejected missing, malformed, readable-by-others and conflicting inputs")
        compose("up", "-d", "--wait", "--wait-timeout", "100", "db", "registry")
        client("/tmp/exercise.py", "publish")
        if mounted:
            client("/tmp/seed_check.py", "setup")
            audit()
        compose("up", "-d", "--force-recreate", "--wait", "--wait-timeout", "100", "db", "registry")
        client("/tmp/exercise.py", "fetch")
        if mounted:
            compose("up", "-d", "--force-recreate", "--wait", "seed")
            client("/tmp/seed_check.py", "restart")
            print("Read-only seed, proxy dependencies and original archives verified after recreation")
            audit()
            print("Container configuration and logs checked before and after recreation")
        print("Publish, replay, reader permissions, digest refusal and fresh retrieval passed")
    finally:
        compose("down", "--volumes", "--timeout", "10")
        if mounted and not supplied:
            docker("image", "rm", env["LAUNCH_IMAGE"])


if __name__ == "__main__":
    main()
