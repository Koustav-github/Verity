from datetime import datetime, timedelta, timezone

import jwt
import pytest

from accounts import security

SECRET = "s" * 40


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv("VERITY_JWT_SECRET", SECRET)


def _mint(secret=SECRET, algorithm="HS256", **overrides):
    claims = {
        "iss": "verity",
        "sub": "usr_1",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        **overrides,
    }
    return jwt.encode(claims, secret, algorithm=algorithm)


def test_passwords_round_trip_and_reject_wrong():
    stored = security.hash_password("correct horse battery")

    assert stored.startswith("$argon2id$")
    assert security.verify_password("correct horse battery", stored) is True
    assert security.verify_password("wrong horse battery", stored) is False


def test_verify_password_treats_a_malformed_hash_as_a_mismatch():
    assert security.verify_password("anything at all", "not-a-hash") is False


def test_access_token_round_trip():
    token = security.create_access_token("usr_1")

    assert security.decode_access_token(token) == "usr_1"


def test_access_token_lasts_fifteen_minutes():
    token = security.create_access_token("usr_1")
    claims = jwt.decode(token, options={"verify_signature": False})

    assert claims["exp"] - claims["iat"] == 15 * 60
    assert security.ACCESS_TOKEN_SECONDS == 15 * 60


def test_expired_token_rejected():
    token = _mint(exp=datetime.now(timezone.utc) - timedelta(seconds=1))

    with pytest.raises(security.InvalidToken):
        security.decode_access_token(token)


def test_token_signed_with_another_secret_rejected():
    with pytest.raises(security.InvalidToken):
        security.decode_access_token(_mint(secret="o" * 40))


def test_token_with_alg_none_rejected():
    forged = jwt.encode(
        {"iss": "verity", "sub": "usr_1", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        key=None,
        algorithm="none",
    )

    with pytest.raises(security.InvalidToken):
        security.decode_access_token(forged)


def test_token_from_another_issuer_rejected():
    with pytest.raises(security.InvalidToken):
        security.decode_access_token(_mint(iss="someone-else"))


def test_token_without_an_expiry_rejected():
    forged = jwt.encode({"iss": "verity", "sub": "usr_1"}, SECRET, algorithm="HS256")

    with pytest.raises(security.InvalidToken):
        security.decode_access_token(forged)


def test_garbage_token_rejected():
    with pytest.raises(security.InvalidToken):
        security.decode_access_token("not.a.token")


@pytest.mark.parametrize("value", [None, "", "short"])
def test_require_jwt_secret_rejects_missing_and_under_32_chars(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("VERITY_JWT_SECRET", raising=False)
    else:
        monkeypatch.setenv("VERITY_JWT_SECRET", value)

    with pytest.raises(RuntimeError, match="VERITY_JWT_SECRET"):
        security.require_jwt_secret()


def test_require_jwt_secret_accepts_a_long_enough_secret():
    security.require_jwt_secret()


def test_new_opaque_token_stores_only_the_hash():
    raw, token_hash = security.new_opaque_token()

    assert raw != token_hash
    assert security.hash_token(raw) == token_hash
    assert len(raw) >= 40


def test_access_token_records_the_reset_it_was_issued_under():
    first = security.create_access_token("usr_1")
    later = security.create_access_token("usr_1", "2026-01-01T00:00:00+00:00")

    assert security.read_access_token(first) == ("usr_1", None)
    assert security.read_access_token(later) == ("usr_1", "2026-01-01T00:00:00+00:00")


def test_token_that_does_not_say_which_session_it_belongs_to_is_rejected():
    with pytest.raises(security.InvalidToken):
        security.read_access_token(_mint())
