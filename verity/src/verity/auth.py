"""Logging in from a script or terminal.

A script has no cookie jar, so it keeps its session in a file only its user can read: one entry
per server, so a token for one server is never sent to another.
"""

import json
import os
from pathlib import Path

import httpx

DEFAULT_ENDPOINT = "http://localhost:8000"
_LOG_IN_AGAIN = "Not logged in to {endpoint}. Run `verity login` first."


class NotLoggedIn(Exception):
    """There is no usable session for this server."""


class LoginFailed(Exception):
    """The server refused the login, or couldn't be reached."""


def _default_path():
    return Path.home() / ".verity" / "credentials"


def _normalize(endpoint):
    return endpoint.rstrip("/")


def _read_all(path):
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_all(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Written beside the real file and swapped in, so a crash or another process reading at the
    # wrong moment never sees half a file. The mode is set at creation, never loosened later.
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        json.dump(data, handle)
    os.replace(temporary, path)


def _save_session(path, endpoint, body):
    data = _read_all(path)
    data[endpoint] = {
        "access_token": body["access_token"],
        "refresh_token": body["refresh_token"],
    }
    _write_all(path, data)


def _load_session(path, endpoint):
    session = _read_all(path).get(endpoint)
    if not isinstance(session, dict) or not session.get("access_token"):
        raise NotLoggedIn(_LOG_IN_AGAIN.format(endpoint=endpoint))
    return session


def _failure_message(response):
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, dict) and detail.get("message"):
        return detail["message"]
    return f"Login failed ({response.status_code})."


def login(*, email, password, endpoint=DEFAULT_ENDPOINT, client=None, path=None):
    """Log in and remember the session for this server. Returns the user."""
    endpoint = _normalize(endpoint)
    client = client or httpx.Client(timeout=30.0)
    try:
        response = client.post(
            f"{endpoint}/auth/login",
            json={"email": email, "password": password, "client": "sdk"},
        )
    except httpx.HTTPError as exc:
        raise LoginFailed(f"Couldn't reach {endpoint}: {type(exc).__name__}") from exc
    if response.status_code != 200:
        raise LoginFailed(_failure_message(response))

    body = response.json()
    _save_session(path or _default_path(), endpoint, body)
    return body["user"]


def logout(*, endpoint=DEFAULT_ENDPOINT, client=None, path=None):
    """End this server's session. The local copy goes either way, so being offline can't leave
    someone believing they've logged out while the tokens sit on disk."""
    endpoint = _normalize(endpoint)
    path = path or _default_path()
    data = _read_all(path)
    session = data.pop(endpoint, None)
    if session:
        client = client or httpx.Client(timeout=30.0)
        try:
            client.post(
                f"{endpoint}/auth/logout", json={"refresh_token": session.get("refresh_token")}
            )
        except httpx.HTTPError:
            pass
    _write_all(path, data)


class SessionAuth(httpx.Auth):
    """Attaches the saved token, and refreshes once when the server says it has expired."""

    # The refresh response has to be read to get the new tokens out of it.
    requires_response_body = True

    def __init__(self, endpoint, path=None):
        self._endpoint = _normalize(endpoint)
        self._path = path or _default_path()

    def auth_flow(self, request):
        session = _load_session(self._path, self._endpoint)
        request.headers["Authorization"] = f"Bearer {session['access_token']}"
        response = yield request
        if response.status_code != 401:
            return

        # Another process using this file may have rotated the session already. Spending the
        # old refresh token now would look like a replay and end the session for everyone.
        latest = _load_session(self._path, self._endpoint)
        if latest["access_token"] != session["access_token"]:
            request.headers["Authorization"] = f"Bearer {latest['access_token']}"
            yield request
            return

        refreshed = yield httpx.Request(
            "POST",
            f"{self._endpoint}/auth/refresh",
            json={"refresh_token": latest.get("refresh_token"), "client": "sdk"},
        )
        if refreshed.status_code != 200:
            raise NotLoggedIn(_LOG_IN_AGAIN.format(endpoint=self._endpoint))

        body = refreshed.json()
        _save_session(self._path, self._endpoint, body)
        request.headers["Authorization"] = f"Bearer {body['access_token']}"
        yield request
