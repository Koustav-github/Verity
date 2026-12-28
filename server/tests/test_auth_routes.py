import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from accounts import security
from accounts.deps import get_account_store, get_mailer, get_rate_limiter
from accounts.ratelimit import SlidingWindowLimiter
from accounts.routes import safe_next
from fake_accounts import FakeAccountStore
from main import app

PASSWORD = "correct horse battery"


class RecordingMailer:
    def __init__(self):
        self.sent = []
        self.error = None

    def __call__(self, *, to, subject, body):
        if self.error:
            raise self.error
        self.sent.append({"to": to, "subject": subject, "body": body})

    def link_in(self, index=-1):
        return re.search(r"https?://\S+", self.sent[index]["body"]).group(0)

    def token(self, index=-1):
        return parse_qs(urlsplit(self.link_in(index)).query)["token"][0]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("VERITY_JWT_SECRET", "s" * 40)
    monkeypatch.setenv("VERITY_WEB_URL", "https://app.example.com")
    monkeypatch.setenv("VERITY_COOKIE_SECURE", "false")
    store = FakeAccountStore()
    mailer = RecordingMailer()
    limiter = SlidingWindowLimiter()
    app.dependency_overrides[get_account_store] = lambda: store
    app.dependency_overrides[get_mailer] = lambda: mailer
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    yield store, mailer, limiter
    app.dependency_overrides.clear()


@pytest.fixture
def client(env):
    return TestClient(app)


def _signup(client, email="alice@example.com", **extra):
    return client.post(
        "/auth/signup",
        json={"full_name": "Alice", "email": email, "password": PASSWORD, **extra},
    )


def _verified_user(client, mailer, email="alice@example.com"):
    _signup(client, email=email)
    client.post("/auth/verify", json={"token": mailer.token(), "password": PASSWORD})


def _login(http, email="alice@example.com", password=PASSWORD, **extra):
    return http.post("/auth/login", json={"email": email, "password": password, **extra})


def _reset_elsewhere(store, user_id, password=PASSWORD):
    """Another request's password reset, landing at a moment the test chooses."""
    assert store.reset_password(
        user_id=user_id,
        password_hash=security.hash_password(password),
        last_reset=store.find_user(user_id=user_id)["sessions_revoked_at"],
        verify_email=False,
    )


def _hours_ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def test_signup_creates_a_user_and_mails_a_verification_link(client, env):
    store, mailer, _ = env

    response = _signup(client)

    assert response.status_code == 202
    user = store.find_user_by_email(email="alice@example.com")
    assert user["full_name"] == "Alice"
    assert user["email_verified_at"] is None
    assert user["password_hash"].startswith("$argon2id$")
    assert mailer.sent[0]["to"] == "alice@example.com"
    assert mailer.link_in().startswith("https://app.example.com/verify?token=")


def test_signup_never_returns_the_password_hash(client):
    assert "password" not in _signup(client).text


def test_signup_with_existing_email_returns_the_same_response(client, env):
    _, mailer, _ = env
    first = _signup(client)
    _ = client.post("/auth/verify", json={"token": mailer.token(), "password": PASSWORD})

    second = _signup(client)

    assert second.status_code == first.status_code
    assert second.json() == first.json()
    # The real owner hears about it; the password isn't changed.
    assert mailer.sent[-1]["to"] == "alice@example.com"
    assert _login(client).status_code == 200


def test_an_attacker_who_signed_up_first_cannot_keep_access_after_the_owner_verifies(client, env):
    store, mailer, _ = env
    attacker_password = "the attackers password"
    owner_password = "the real owners password"
    client.post(
        "/auth/signup",
        json={"full_name": "Mallory", "email": "alice@example.com", "password": attacker_password},
    )
    client.post(
        "/auth/signup",
        json={"full_name": "Alice", "email": "alice@example.com", "password": owner_password},
    )

    client.post("/auth/verify", json={"token": mailer.token(), "password": owner_password})

    assert _login(client, password=attacker_password).status_code == 401
    assert _login(client, password=owner_password).status_code == 200
    assert store.find_user_by_email(email="alice@example.com")["full_name"] == "Alice"


def test_a_link_requested_by_an_attacker_cannot_set_the_attackers_password(client, env):
    store, mailer, _ = env
    owner_password = "the real owners password"
    attacker_password = "the attackers password"
    client.post(
        "/auth/signup",
        json={"full_name": "Alice", "email": "alice@example.com", "password": owner_password},
    )
    owners_link = mailer.token()
    # While the owner's email is on its way, an attacker asks for another link with their own
    # password. The owner, reasonably, clicks the newest email.
    client.post(
        "/auth/resend-verification",
        json={"email": "alice@example.com", "password": attacker_password},
    )
    attackers_link = mailer.token()

    response = client.post(
        "/auth/verify", json={"token": attackers_link, "password": owner_password}
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "password_mismatch"
    assert store.find_user_by_email(email="alice@example.com")["email_verified_at"] is None

    # The owner's own link still works, and only ever with the owner's password.
    assert client.post(
        "/auth/verify", json={"token": owners_link, "password": owner_password}
    ).status_code == 200
    assert _login(client, password=attacker_password).status_code == 401
    assert _login(client, password=owner_password).status_code == 200


def test_a_wrong_password_does_not_use_up_the_link(client, env):
    _, mailer, _ = env
    _signup(client)
    token = mailer.token()

    wrong = client.post("/auth/verify", json={"token": token, "password": "not the right one"})
    right = client.post("/auth/verify", json={"token": token, "password": PASSWORD})

    assert wrong.status_code == 401
    assert right.status_code == 200


def test_opening_a_link_without_a_password_verifies_nothing(client, env):
    store, mailer, _ = env
    _signup(client)

    # What a mail scanner following links amounts to.
    response = client.post("/auth/verify", json={"token": mailer.token()})

    assert response.status_code == 422
    assert store.find_user_by_email(email="alice@example.com")["email_verified_at"] is None


def test_a_link_cannot_change_the_password_once_verified(client, env):
    _, mailer, _ = env
    owner_password = "the real owners password"
    client.post(
        "/auth/signup",
        json={"full_name": "Alice", "email": "alice@example.com", "password": owner_password},
    )
    owners_link = mailer.token()
    client.post(
        "/auth/signup",
        json={"full_name": "Mallory", "email": "alice@example.com", "password": "attackers password"},
    )
    attackers_link = mailer.token()
    client.post("/auth/verify", json={"token": owners_link, "password": owner_password})

    response = client.post(
        "/auth/verify", json={"token": attackers_link, "password": "attackers password"}
    )

    assert response.json()["already_verified"] is True
    assert _login(client, password=owner_password).status_code == 200
    assert _login(client, password="attackers password").status_code == 401


def test_pending_password_is_stored_hashed(client, env):
    store, _, _ = env

    _signup(client)

    row = next(iter(store.email_tokens.values()))
    assert row["pending_password_hash"].startswith("$argon2id$")
    assert PASSWORD not in str(row)


def test_emails_to_an_unverified_address_contain_nothing_the_signup_form_controlled(client, env):
    _, mailer, _ = env

    client.post(
        "/auth/signup",
        json={
            "full_name": "Visit evil.example to claim your prize",
            "email": "alice@example.com",
            "password": PASSWORD,
        },
    )

    assert "evil.example" not in mailer.sent[-1]["body"]
    assert "evil.example" not in mailer.sent[-1]["subject"]


def test_reset_email_contains_no_name_because_the_account_may_be_unverified(client, env):
    _, mailer, _ = env
    client.post(
        "/auth/signup",
        json={
            "full_name": "Visit evil.example now",
            "email": "alice@example.com",
            "password": PASSWORD,
        },
    )

    client.post("/auth/forgot-password", json={"email": "alice@example.com"})

    assert "evil.example" not in mailer.sent[-1]["body"]


def test_a_name_with_line_breaks_or_control_characters_is_rejected(client):
    response = client.post(
        "/auth/signup",
        json={"full_name": "Alice\n\nClick here", "email": "a@example.com", "password": PASSWORD},
    )

    assert response.status_code == 422


def test_a_refresh_from_the_cookie_never_exposes_the_token_to_javascript(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    _login(client)

    # Script running in the page can send this body, but must not read the cookie's value.
    response = client.post("/auth/refresh", json={"client": "sdk"})

    assert response.status_code == 200
    assert "refresh_token" not in response.json()
    assert "verity_refresh=" in response.headers["set-cookie"]


def test_a_refresh_that_loses_a_race_with_a_password_reset_does_not_survive_it(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    token = _login(client, client="sdk").json()["refresh_token"]
    real_save = store.save_refresh_token

    def reset_lands_mid_refresh(**kwargs):
        # The reset commits after this refresh passed its checks, before its insert.
        _reset_elsewhere(store, kwargs["user_id"])
        real_save(**kwargs)

    store.save_refresh_token = reset_lands_mid_refresh

    response = client.post("/auth/refresh", json={"refresh_token": token, "client": "sdk"})

    store.save_refresh_token = real_save
    assert response.status_code == 401
    assert not any(row["revoked_at"] is None for row in store.refresh_tokens.values())


def test_a_session_from_before_a_reset_is_refused_even_if_read_just_before_it(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    token = _login(client, client="sdk").json()["refresh_token"]
    real_find = store.find_refresh_token

    def reset_lands_right_after_the_read(**kwargs):
        # This refresh holds a copy showing the token as live. The reset happens now.
        row = real_find(**kwargs)
        _reset_elsewhere(store, row["user_id"])
        return row

    store.find_refresh_token = reset_lands_right_after_the_read

    response = client.post("/auth/refresh", json={"refresh_token": token, "client": "sdk"})

    store.find_refresh_token = real_find
    assert response.status_code == 401
    assert not any(row["revoked_at"] is None for row in store.refresh_tokens.values())


def test_a_login_after_a_reset_can_still_refresh(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    user = store.find_user_by_email(email="alice@example.com")
    _reset_elsewhere(store, user["id"])

    token = _login(client, client="sdk").json()["refresh_token"]

    assert client.post("/auth/refresh", json={"refresh_token": token}).status_code == 200


def test_forgot_password_mail_failure_gives_the_same_response(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    mailer.error = RuntimeError("SES rejected it")

    known = client.post("/auth/forgot-password", json={"email": "alice@example.com"})
    unknown = client.post("/auth/forgot-password", json={"email": "nobody@example.com"})

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()


def test_resend_mail_failure_gives_the_same_response(client, env):
    _, mailer, _ = env
    _signup(client)
    mailer.error = RuntimeError("SES rejected it")

    known = client.post(
        "/auth/resend-verification", json={"email": "alice@example.com", "password": PASSWORD}
    )
    unknown = client.post(
        "/auth/resend-verification", json={"email": "nobody@example.com", "password": PASSWORD}
    )

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()



def test_resend_binds_the_new_link_to_the_password_it_was_given(client, env):
    _, mailer, _ = env
    client.post(
        "/auth/signup",
        json={"full_name": "Mallory", "email": "alice@example.com", "password": "attackers password"},
    )
    owner_password = "the real owners password"

    client.post(
        "/auth/resend-verification", json={"email": "alice@example.com", "password": owner_password}
    )
    client.post("/auth/verify", json={"token": mailer.token(), "password": owner_password})

    assert _login(client, password=owner_password).status_code == 200
    assert _login(client, password="attackers password").status_code == 401


def test_failed_logins_from_one_address_do_not_lock_out_the_same_email_elsewhere(client, env):
    _, mailer, limiter = env
    _verified_user(client, mailer)
    attacker = TestClient(app, client=("203.0.113.9", 50000))
    owner = TestClient(app, client=("198.51.100.7", 50000))

    for _ in range(11):
        last = _login(attacker, password="not the right one")
    assert last.status_code == 429

    assert _login(owner).status_code == 200


def test_many_addresses_guessing_one_password_are_still_stopped(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    codes = []
    for n in range(101):
        guesser = TestClient(app, client=(f"203.0.113.{n}", 50000))
        codes.append(_login(guesser, password="not the right one").status_code)

    assert codes[:100] == [401] * 100
    assert codes[100] == 429


def test_successful_logins_do_not_count_against_the_limit(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)

    codes = [_login(client).status_code for _ in range(15)]

    assert codes == [200] * 15


def test_a_lockout_does_not_let_a_correct_password_through(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    for _ in range(10):
        _login(client, password="not the right one")

    assert _login(client).status_code == 429


def test_email_case_is_one_account(client, env):
    store, mailer, _ = env

    _signup(client, email="Alice@Example.COM")
    _signup(client, email="alice@example.com")
    client.post("/auth/verify", json={"token": mailer.token(), "password": PASSWORD})

    assert len(store.users) == 1
    assert _login(client, email="ALICE@EXAMPLE.COM").status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"full_name": "A", "email": "a@example.com", "password": "short"},
        {"full_name": "A", "email": "a@example.com", "password": "x" * 129},
        {"full_name": "A", "email": "not-an-email", "password": PASSWORD},
        {"full_name": "   ", "email": "a@example.com", "password": PASSWORD},
    ],
)
def test_signup_validates_its_input(client, body):
    assert client.post("/auth/signup", json=body).status_code == 422


def test_signup_reports_a_mail_failure_instead_of_claiming_the_email_was_sent(client, env):
    _, mailer, _ = env
    mailer.error = RuntimeError("SES rejected it")

    response = _signup(client)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "email_failed"
    # The account exists, so trying again resends instead of failing as a duplicate.
    mailer.error = None
    assert _signup(client).status_code == 202


def test_login_before_verifying_is_refused_with_a_code(client):
    _signup(client)

    response = _login(client)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "email_not_verified"


def test_wrong_password_and_unknown_email_give_an_identical_response(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)

    wrong_password = _login(client, password="not the right one")
    unknown_email = _login(client, email="nobody@example.com")

    assert wrong_password.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert wrong_password.json()["detail"]["code"] == "invalid_credentials"


def test_an_unverified_account_with_the_wrong_password_reveals_nothing(client):
    _signup(client)

    assert _login(client, password="not the right one").status_code == 401


def test_login_issues_a_working_access_token_and_an_http_only_cookie(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)

    response = _login(client)

    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert "refresh_token" not in body
    assert "password_hash" not in body["user"]
    cookie = response.headers["set-cookie"]
    assert "verity_refresh=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/auth" in cookie

    me = client.get("/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "alice@example.com"
    assert me.json()["workspaces"] == []


def test_sdk_login_returns_the_refresh_token_in_the_body_and_sets_no_cookie(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)

    response = _login(client, client="sdk")

    assert response.json()["refresh_token"]
    assert "set-cookie" not in response.headers


def test_cookie_is_secure_unless_explicitly_disabled(client, env, monkeypatch):
    _, mailer, _ = env
    _verified_user(client, mailer)
    monkeypatch.delenv("VERITY_COOKIE_SECURE")

    assert "Secure" in _login(client).headers["set-cookie"]


def test_verify_is_single_use(client, env):
    _, mailer, _ = env
    _signup(client)
    token = mailer.token()

    first = client.post("/auth/verify", json={"token": token, "password": PASSWORD})
    second = client.post("/auth/verify", json={"token": token, "password": PASSWORD})

    assert first.status_code == 200
    assert first.json()["already_verified"] is False
    assert second.status_code == 200
    assert second.json()["already_verified"] is True


def test_verify_returns_the_email_only_after_the_password_checked_out(client, env):
    _, mailer, _ = env
    _signup(client)
    token = mailer.token()

    verified = client.post("/auth/verify", json={"token": token, "password": PASSWORD})
    again = client.post("/auth/verify", json={"token": token, "password": "not the right one"})

    assert verified.json()["email"] == "alice@example.com"
    assert "email" not in again.json()


def test_verify_expired_token_rejected(client, env):
    store, mailer, _ = env
    _signup(client)
    token = mailer.token()
    for row in store.email_tokens.values():
        row["expires_at"] = _hours_ago(1)

    response = client.post("/auth/verify", json={"token": token, "password": PASSWORD})

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "token_expired"
    assert _login(client).status_code == 403


def test_verify_unknown_token_rejected(client):
    response = client.post("/auth/verify", json={"token": "made-up", "password": PASSWORD})

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_token"


def test_verification_link_lasts_a_day(client, env):
    store, _, _ = env
    _signup(client)

    row = next(iter(store.email_tokens.values()))
    remaining = datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc)
    assert timedelta(hours=23, minutes=59) < remaining <= timedelta(hours=24)


def test_a_reset_token_cannot_verify_an_email(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})

    response = client.post("/auth/verify", json={"token": mailer.token(), "password": PASSWORD})

    assert response.status_code == 400


def test_resend_verification_responds_the_same_for_unknown_emails(client, env):
    _, mailer, _ = env
    _signup(client)
    before = len(mailer.sent)

    known = client.post(
        "/auth/resend-verification", json={"email": "alice@example.com", "password": PASSWORD}
    )
    unknown = client.post(
        "/auth/resend-verification", json={"email": "nobody@example.com", "password": PASSWORD}
    )

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert len(mailer.sent) == before + 1


def test_refresh_rotates_and_the_new_token_works(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    first = _login(client, client="sdk").json()["refresh_token"]

    refreshed = client.post("/auth/refresh", json={"refresh_token": first, "client": "sdk"})

    assert refreshed.status_code == 200
    second = refreshed.json()["refresh_token"]
    assert second != first
    assert client.post(
        "/auth/refresh", json={"refresh_token": second, "client": "sdk"}
    ).status_code == 200


def test_refresh_works_from_the_cookie_alone(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    _login(client)

    response = client.post("/auth/refresh")

    assert response.status_code == 200
    assert response.json()["access_token"]
    assert "verity_refresh=" in response.headers["set-cookie"]


def test_refresh_without_any_token_is_rejected(client):
    assert client.post("/auth/refresh").status_code == 401


def test_expired_refresh_token_rejected(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    token = _login(client, client="sdk").json()["refresh_token"]
    for row in store.refresh_tokens.values():
        row["expires_at"] = _hours_ago(1)

    assert client.post("/auth/refresh", json={"refresh_token": token}).status_code == 401


def test_refresh_token_lasts_thirty_days(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    _login(client, client="sdk")

    row = next(iter(store.refresh_tokens.values()))
    remaining = datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc)
    assert timedelta(days=29, hours=23) < remaining <= timedelta(days=30)


def test_reused_refresh_token_revokes_family(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    first = _login(client, client="sdk").json()["refresh_token"]
    second = client.post(
        "/auth/refresh", json={"refresh_token": first, "client": "sdk"}
    ).json()["refresh_token"]
    # Past the race grace: this is a stolen or replayed token, not two tabs.
    stale = _hours_ago(1)
    for row in store.refresh_tokens.values():
        if row["revoked_at"]:
            row["revoked_at"] = stale

    replay = client.post("/auth/refresh", json={"refresh_token": first})

    assert replay.status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": second}).status_code == 401


def test_concurrent_refresh_within_grace_does_not_revoke(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    first = _login(client, client="sdk").json()["refresh_token"]
    tab_one = client.post("/auth/refresh", json={"refresh_token": first, "client": "sdk"})

    # A second tab sent the same token a moment later.
    tab_two = client.post("/auth/refresh", json={"refresh_token": first, "client": "sdk"})

    assert tab_two.status_code == 200
    assert client.post(
        "/auth/refresh", json={"refresh_token": tab_one.json()["refresh_token"]}
    ).status_code == 200


def test_grace_does_not_bring_back_a_session_after_logout(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    token = _login(client, client="sdk").json()["refresh_token"]

    client.post("/auth/logout", json={"refresh_token": token})

    assert client.post("/auth/refresh", json={"refresh_token": token}).status_code == 401


def test_logout_revokes_and_clears_the_cookie(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    _login(client)

    response = client.post("/auth/logout")

    assert response.status_code == 200
    assert 'verity_refresh=""' in response.headers["set-cookie"]
    assert client.post("/auth/refresh").status_code == 401


def test_forgot_password_response_is_identical_for_unknown_emails(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    before = len(mailer.sent)

    known = client.post("/auth/forgot-password", json={"email": "alice@example.com"})
    unknown = client.post("/auth/forgot-password", json={"email": "nobody@example.com"})

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert len(mailer.sent) == before + 1
    assert mailer.link_in().startswith("https://app.example.com/reset-password?token=")


def test_reset_link_lasts_an_hour(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})

    row = [r for r in store.email_tokens.values() if r["purpose"] == "reset"][0]
    remaining = datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc)
    assert timedelta(minutes=59) < remaining <= timedelta(hours=1)


def test_reset_sets_the_password_is_single_use_and_revokes_sessions(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    session = _login(client, client="sdk").json()["refresh_token"]
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})
    token = mailer.token()
    new_password = "a brand new password"

    first = client.post("/auth/reset-password", json={"token": token, "password": new_password})
    second = client.post(
        "/auth/reset-password", json={"token": token, "password": "yet another password"}
    )

    assert first.status_code == 200
    assert second.status_code == 400
    assert _login(client).status_code == 401
    assert _login(client, password=new_password).status_code == 200
    assert client.post("/auth/refresh", json={"refresh_token": session}).status_code == 401


def test_reset_rejects_a_short_password(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})

    response = client.post(
        "/auth/reset-password", json={"token": mailer.token(), "password": "short"}
    )

    assert response.status_code == 422


def test_reset_expired_token_rejected(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})
    token = mailer.token()
    for row in store.email_tokens.values():
        if row["purpose"] == "reset":
            row["expires_at"] = _hours_ago(1)

    response = client.post(
        "/auth/reset-password", json={"token": token, "password": "a brand new password"}
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "token_expired"


def test_verify_email_token_cannot_reset_a_password(client, env):
    _, mailer, _ = env
    _signup(client)

    response = client.post(
        "/auth/reset-password", json={"token": mailer.token(), "password": "a brand new password"}
    )

    assert response.status_code == 400


@pytest.mark.parametrize(
    "value",
    [
        "//evil.com",
        "https://evil.com",
        "\\\\evil.com",
        "/\\evil.com",
        "/\t/evil.com",
        "evil.com",
        "",
        None,
    ],
)
def test_next_parameter_rejects_off_site_targets(value):
    assert safe_next(value) is None


def test_next_parameter_accepts_a_path_on_this_site():
    assert safe_next("/join/abc") == "/join/abc"


def test_signup_carries_next_through_the_verification_link(client, env):
    _, mailer, _ = env

    _signup(client, next="/join/abc")

    assert parse_qs(urlsplit(mailer.link_in()).query)["next"] == ["/join/abc"]


def test_signup_drops_an_off_site_next(client, env):
    _, mailer, _ = env

    _signup(client, next="//evil.com")

    assert "next" not in parse_qs(urlsplit(mailer.link_in()).query)


def test_login_is_rate_limited_per_email(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)

    codes = [_login(client, password="not the right one").status_code for _ in range(11)]

    assert codes[:10] == [401] * 10
    assert codes[10] == 429


def test_rate_limit_on_one_email_does_not_lock_out_another(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    for _ in range(11):
        _login(client, email="someone-else@example.com")

    assert _login(client).status_code == 200


def test_limiter_is_per_key_and_forgets_after_the_window():
    now = [0.0]
    limiter = SlidingWindowLimiter(clock=lambda: now[0])

    assert limiter.hit("k", limit=1, window=60) is True
    assert limiter.hit("k", limit=1, window=60) is False
    assert limiter.hit("other", limit=1, window=60) is True
    now[0] = 61.0
    assert limiter.hit("k", limit=1, window=60) is True


def test_a_slot_is_reserved_before_the_slow_password_check():
    limiter = SlidingWindowLimiter()
    limits = [("a", 1), ("b", 5)]

    assert limiter.reserve(limits, window=60) is True
    # A second request arriving while the first is still hashing can't get a slot too.
    assert limiter.reserve(limits, window=60) is False


def test_a_rejected_reservation_counts_against_nothing():
    limiter = SlidingWindowLimiter()
    limiter.reserve([("full", 1)], window=60)

    assert limiter.reserve([("other", 1), ("full", 1)], window=60) is False
    assert limiter.reserve([("other", 1)], window=60) is True


def test_releasing_a_reservation_gives_the_slot_back():
    limiter = SlidingWindowLimiter()
    limits = [("a", 1)]
    limiter.reserve(limits, window=60)

    limiter.release(limits)

    assert limiter.reserve(limits, window=60) is True


def test_reloading_pages_often_does_not_end_a_session(client, env):
    # Every page load refreshes, so someone working normally does this all day, and a whole
    # office can share one address. Being rate limited here would look like being logged out.
    _, mailer, _ = env
    _verified_user(client, mailer)
    _login(client)

    codes = [client.post("/auth/refresh").status_code for _ in range(60)]

    assert set(codes) == {200}


def test_refreshing_is_still_limited_eventually(client, env):
    _, _, limiter = env
    for _ in range(600):
        limiter.hit("refresh:ip:testclient", limit=600, window=900)

    assert client.post("/auth/refresh").status_code == 429


def test_get_me_requires_a_token(client):
    assert client.get("/me").status_code == 401


@pytest.mark.parametrize(
    "header", ["", "Bearer", "Bearer not.a.token", "Basic abc", "bearer"]
)
def test_get_me_rejects_a_bad_authorization_header(client, header):
    assert client.get("/me", headers={"Authorization": header}).status_code == 401


def test_a_token_for_a_deleted_user_is_rejected(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    token = _login(client).json()["access_token"]
    store.users.clear()

    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_server_refuses_to_start_without_secret(monkeypatch):
    monkeypatch.delenv("VERITY_JWT_SECRET", raising=False)

    with pytest.raises(RuntimeError, match="VERITY_JWT_SECRET"):
        with TestClient(app):
            pass


def test_access_token_module_is_what_the_routes_use(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)

    token = _login(client).json()["access_token"]

    assert security.decode_access_token(token).startswith("usr_")


def test_an_access_token_from_before_a_reset_stops_working(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    old = _login(client).json()["access_token"]
    assert client.get("/me", headers={"Authorization": f"Bearer {old}"}).status_code == 200
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})
    new_password = "a brand new password"
    client.post("/auth/reset-password", json={"token": mailer.token(), "password": new_password})

    fresh = _login(client, password=new_password).json()["access_token"]

    assert client.get("/me", headers={"Authorization": f"Bearer {old}"}).status_code == 401
    assert client.get("/me", headers={"Authorization": f"Bearer {fresh}"}).status_code == 200


def test_a_login_that_loses_a_race_with_a_password_reset_does_not_survive_it(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    real_save = store.save_refresh_token

    def reset_lands_mid_login(**kwargs):
        # The old password has already checked out. The reset commits before the insert.
        _reset_elsewhere(store, kwargs["user_id"], password="a brand new password")
        real_save(**kwargs)

    store.save_refresh_token = reset_lands_mid_login

    response = _login(client)

    store.save_refresh_token = real_save
    assert response.status_code == 401
    assert "set-cookie" not in response.headers
    assert not any(row["revoked_at"] is None for row in store.refresh_tokens.values())


def test_a_reset_ends_every_other_reset_link(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})
    unused = mailer.token()
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})
    client.post(
        "/auth/reset-password", json={"token": mailer.token(), "password": "a brand new password"}
    )

    response = client.post(
        "/auth/reset-password", json={"token": unused, "password": "an intruders password"}
    )

    assert response.status_code == 400
    assert all(r["used_at"] for r in store.email_tokens.values() if r["purpose"] == "reset")
    assert _login(client, password="a brand new password").status_code == 200


def test_a_reset_link_read_just_before_another_reset_is_refused(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})
    real_consume = store.consume_email_token

    def another_reset_lands_first(**kwargs):
        user = store.find_user_by_email(email="alice@example.com")
        _reset_elsewhere(store, user["id"])
        return real_consume(**kwargs)

    store.consume_email_token = another_reset_lands_first

    response = client.post(
        "/auth/reset-password", json={"token": mailer.token(), "password": "an intruders password"}
    )

    store.consume_email_token = real_consume
    assert response.status_code == 400
    assert _login(client).status_code == 200


def test_a_reset_requested_after_a_reset_still_works(client, env):
    _, mailer, _ = env
    _verified_user(client, mailer)
    for new_password in ("a brand new password", "a second new password"):
        client.post("/auth/forgot-password", json={"email": "alice@example.com"})
        response = client.post(
            "/auth/reset-password", json={"token": mailer.token(), "password": new_password}
        )
        assert response.status_code == 200
    assert _login(client, password="a second new password").status_code == 200


def test_only_one_of_two_simultaneous_resets_wins(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    client.post("/auth/forgot-password", json={"email": "alice@example.com"})
    real_find = store.find_user

    def another_reset_lands_right_after_the_read(**kwargs):
        store.find_user = real_find
        row = real_find(**kwargs)
        _reset_elsewhere(store, row["id"], password="the winning password")
        return row

    store.find_user = another_reset_lands_right_after_the_read

    response = client.post(
        "/auth/reset-password", json={"token": mailer.token(), "password": "the losing password"}
    )

    assert response.status_code == 400
    assert _login(client, password="the losing password").status_code == 401
    assert _login(client, password="the winning password").status_code == 200


def test_a_token_issued_while_a_reset_is_landing_does_not_outlive_it(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    user = store.find_user_by_email(email="alice@example.com")
    token = _login(client).json()["access_token"]
    # The reset took its timestamp before this login, but its write only landed afterwards.
    store.users[user["id"]]["sessions_revoked_at"] = _hours_ago(1)

    response = client.get("/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


def test_a_refresh_token_issued_while_a_reset_is_landing_does_not_outlive_it(client, env):
    store, mailer, _ = env
    _verified_user(client, mailer)
    user = store.find_user_by_email(email="alice@example.com")
    token = _login(client, client="sdk").json()["refresh_token"]
    # The reset took its timestamp before this login, and its write landed afterwards. It hasn't
    # reached the refresh tokens yet, so this one still looks live and newer than the reset.
    store.users[user["id"]]["sessions_revoked_at"] = _hours_ago(1)

    response = client.post("/auth/refresh", json={"refresh_token": token})

    assert response.status_code == 401
