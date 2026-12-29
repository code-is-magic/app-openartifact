"""Bootstrap two private raw repositories on a fresh disposable registry only."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection, HTTPException
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from uuid import UUID

_REPOS = ("ansible-firstparty", "ansible-approved")


def _post(
    headers: dict[str, str], route: str, body: dict[str, object], expected: int = 201
) -> dict[str, object]:
    # Direct POST only. Keep passwords, session cookies, tokens and server bodies out of errors.
    conn = HTTPConnection("registry", 8080, timeout=20)
    try:
        conn.request("POST", "/api/v1/" + route, json.dumps(body), headers)
        with conn.getresponse() as response:
            if response.status != expected:
                raise RuntimeError(f"{route} returned HTTP {response.status}")
            if route == "auth/login":
                cookies = SimpleCookie()
                for value in response.headers.get_all("Set-Cookie", []):
                    cookies.load(value)
                headers["Cookie"] = "; ".join(
                    f"{name}={cookies[name].value}" for name in ("oa_session", "oa_csrf")
                )
                headers["X-CSRF-Token"] = cookies["oa_csrf"].value
            if expected == 204:
                return {}
            result = json.loads(response.read(65536))
            if not isinstance(result, dict):
                raise ValueError("expected an object")
            return result
    except (CookieError, HTTPException, KeyError, OSError, ValueError) as exc:
        raise RuntimeError(f"{route} failed ({type(exc).__name__})") from None
    finally:
        conn.close()


def _id(result: dict[str, object], step: str) -> str:
    try:
        return str(UUID(str(result.get("id"))))
    except ValueError:
        raise RuntimeError(f"{step} missing valid ID") from None


def _grant(admin: dict[str, str], name: str, actions: list[str]) -> dict[str, str]:
    account = _id(_post(admin, "service-accounts", {"name": name}), "service account")
    policy = _post(admin, "permission-targets", {
        "name": name, "repository_filter": "|".join(_REPOS),
        "path_pattern": ".*", "actions": actions,
    })
    target = _id(policy, "permission target")
    _post(admin, f"permission-targets/{target}/assignments", {
        "principal_type": "user", "principal_id": account,
    }, 204)
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    result = _post(admin, f"users/{account}/tokens", {
        "name": name, "kind": "deploy", "scopes": [target],
        "expires_at": expires.isoformat(timespec="seconds"),
    })
    token = result.get("token")
    if not isinstance(token, str) or not re.fullmatch("oa_dep_[0-9a-f]{64}", token):
        raise RuntimeError("expected a deploy token")
    return {"Authorization": f"Bearer {token}"}


def provision() -> tuple[dict[str, str], dict[str, str]]:
    """Return temporary publisher and reader headers. Run once per fresh test instance."""
    # OpenArtifact 0.33 requires a session to issue tokens, even for an administrator.
    try:
        password = Path("/run/test/admin-password").read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, UnicodeError):
        raise RuntimeError("cannot read the test admin password") from None
    if not password:
        raise RuntimeError("missing test admin password")
    admin = {"Content-Type": "application/json"}
    _post(admin, "auth/login", {"username": "admin", "password": password}, 200)
    try:
        for repo in _REPOS:
            _post(admin, "repositories", {
                "name": repo, "format": "raw", "repo_type": "hosted", "public": False,
                "immutable_releases": True, "presign_downloads": False,
            })
        return _grant(admin, "archive-publisher", ["read", "write"]), _grant(
            admin, "archive-reader", ["read"]
        )
    finally:
        _post(admin, "auth/logout", {}, 204)
