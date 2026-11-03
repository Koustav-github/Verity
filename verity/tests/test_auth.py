import json
import stat
import sys

import httpx
import pytest

from verity import auth as auth_module
from verity.auth import NotLoggedIn, SessionAuth, login, logout

ENDPOINT = "http://verity-server.test"


@pytest.fixture
def path(tmp_path):
    return tmp_path / "dir" / "credentials"


def _store(path, endpoint=ENDPOINT, access="access-1", refresh="refresh-1"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({endpoint: {"access_token": access, "refresh_token": refresh}}))


def _login_client(captured=None, status=200):
    def handler(request):
        if captured is not None:
            captured.append(request)
        if status != 200:
            return httpx.Response(status, json={"detail": {"code": "x", "message": "Nope."}})
        return httpx.Response(
            200,
            json={
                "access_token": "access-1",
                "refresh_token": "refresh-1",
                "user": {"email": "a@example.com"},
            },
        )

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_login_asks_for_a_refresh_token_and_stores_only_what_the_server_returned(path):
    captured = []

    user = login(
        email="a@example.com",
        password="correct horse",
        endpoint=ENDPOINT,
        client=_login_client(captured),
        path=path,
    )

    assert user == {"email": "a@example.com"}
    sent = json.loads(captured[0].content)
    assert sent["client"] == "sdk"
    assert str(captured[0].url) == f"{ENDPOINT}/auth/login"
    assert json.loads(path.read_text()) == {
        ENDPOINT: {"access_token": "access-1", "refresh_token": "refresh-1"}
    }
    assert "correct horse" not in path.read_text()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes don't apply on Windows")
def test_credentials_file_is_readable_only_by_the_user(path):
    login(email="a", password="b", endpoint=ENDPOINT, client=_login_client(), path=path)

    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_failed_login_stores_nothing_and_says_why(path):
    with pytest.raises(auth_module.LoginFailed, match="Nope"):
        login(email="a", password="b", endpoint=ENDPOINT, client=_login_client(status=401), path=path)

    assert not path.exists()


def test_logging_in_elsewhere_keeps_the_other_endpoints_session(path):
    _store(path, endpoint="http://other.test")

    login(email="a", password="b", endpoint=ENDPOINT, client=_login_client(), path=path)

    assert set(json.loads(path.read_text())) == {"http://other.test", ENDPOINT}


def test_logout_revokes_on_the_server_and_forgets_only_that_endpoint(path):
    _store(path)
    data = json.loads(path.read_text())
    data["http://other.test"] = {"access_token": "x", "refresh_token": "y"}
    path.write_text(json.dumps(data))
    captured = []

    logout(endpoint=ENDPOINT, client=_login_client(captured), path=path)

    assert str(captured[0].url) == f"{ENDPOINT}/auth/logout"
    assert json.loads(captured[0].content)["refresh_token"] == "refresh-1"
    assert set(json.loads(path.read_text())) == {"http://other.test"}


def test_logout_forgets_the_session_even_if_the_server_is_unreachable(path):
    _store(path)

    def handler(request):
        raise httpx.ConnectError("down")

    logout(endpoint=ENDPOINT, client=httpx.Client(transport=httpx.MockTransport(handler)), path=path)

    assert json.loads(path.read_text()) == {}


def _client_with(handler, path):
    return httpx.Client(
        transport=httpx.MockTransport(handler), auth=SessionAuth(ENDPOINT, path=path)
    )


def test_session_auth_attaches_the_bearer_token(path):
    _store(path)
    seen = []

    def handler(request):
        seen.append(request.headers["Authorization"])
        return httpx.Response(200)

    _client_with(handler, path).get(f"{ENDPOINT}/me")

    assert seen == ["Bearer access-1"]


def test_session_auth_refreshes_once_on_401_and_retries(path):
    _store(path)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/auth/refresh":
            assert json.loads(request.content) == {"refresh_token": "refresh-1", "client": "sdk"}
            return httpx.Response(
                200, json={"access_token": "access-2", "refresh_token": "refresh-2"}
            )
        if request.headers["Authorization"] == "Bearer access-1":
            return httpx.Response(401)
        return httpx.Response(200, json={"ok": True})

    response = _client_with(handler, path).get(f"{ENDPOINT}/me")

    assert response.json() == {"ok": True}
    assert calls == ["/me", "/auth/refresh", "/me"]
    assert json.loads(path.read_text())[ENDPOINT] == {
        "access_token": "access-2",
        "refresh_token": "refresh-2",
    }


def test_session_auth_retries_a_multipart_upload_intact_after_refreshing(path):
    _store(path)
    bodies = []

    def handler(request):
        if request.url.path == "/auth/refresh":
            return httpx.Response(200, json={"access_token": "a2", "refresh_token": "r2"})
        bodies.append(request.read())
        if request.headers["Authorization"] == "Bearer access-1":
            return httpx.Response(401)
        return httpx.Response(200)

    _client_with(handler, path).post(
        f"{ENDPOINT}/ingest", files={"artifact": ("artifact", b"model-bytes")}
    )

    assert len(bodies) == 2
    assert b"model-bytes" in bodies[1]


def test_session_auth_raises_not_logged_in_when_refresh_fails(path):
    _store(path)

    def handler(request):
        return httpx.Response(401)

    with pytest.raises(NotLoggedIn, match="verity login"):
        _client_with(handler, path).get(f"{ENDPOINT}/me")


def test_session_auth_does_not_loop_when_the_new_token_is_also_rejected(path):
    _store(path)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/auth/refresh":
            return httpx.Response(200, json={"access_token": "a2", "refresh_token": "r2"})
        return httpx.Response(401)

    response = _client_with(handler, path).get(f"{ENDPOINT}/me")

    assert response.status_code == 401
    assert calls == ["/me", "/auth/refresh", "/me"]


def test_session_auth_uses_a_token_another_process_already_refreshed(path):
    _store(path)
    calls = []

    def handler(request):
        calls.append((request.url.path, request.headers.get("Authorization")))
        if request.headers.get("Authorization") == "Bearer access-1":
            # Meanwhile another process rotated the session and wrote the file.
            _store(path, access="access-2", refresh="refresh-2")
            return httpx.Response(401)
        return httpx.Response(200)

    response = _client_with(handler, path).get(f"{ENDPOINT}/me")

    assert response.status_code == 200
    assert "/auth/refresh" not in [c[0] for c in calls]


def test_missing_credentials_raises_not_logged_in(path):
    def handler(request):
        raise AssertionError("no request should be sent without a session")

    with pytest.raises(NotLoggedIn, match="verity login"):
        _client_with(handler, path).get(f"{ENDPOINT}/me")


def test_tokens_for_one_endpoint_are_not_sent_to_another(path):
    _store(path, endpoint="http://other.test")

    def handler(request):
        raise AssertionError("another endpoint's token must not be sent here")

    with pytest.raises(NotLoggedIn):
        _client_with(handler, path).get(f"{ENDPOINT}/me")


def test_a_trailing_slash_is_the_same_endpoint(path):
    login(email="a", password="b", endpoint=f"{ENDPOINT}/", client=_login_client(), path=path)

    assert set(json.loads(path.read_text())) == {ENDPOINT}


def test_a_corrupt_credentials_file_means_log_in_again(path):
    path.parent.mkdir(parents=True)
    path.write_text("{not json")

    def handler(request):
        raise AssertionError("no request should be sent")

    with pytest.raises(NotLoggedIn):
        _client_with(handler, path).get(f"{ENDPOINT}/me")
