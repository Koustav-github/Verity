"""Password hashing, access tokens, and the opaque tokens behind links and refresh.

Only hashes of opaque tokens are ever stored. A database read then can't be turned into a
working invite link, reset link or session, the same reason passwords aren't stored either.
"""

import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

ACCESS_TOKEN_SECONDS = 15 * 60

_ALGORITHM = "HS256"
_ISSUER = "verity"
_MIN_SECRET_LENGTH = 32

_hasher = PasswordHasher()
# Hashed once, on first use, so login can burn the same time for an unknown email as it does
# for a known one. Without this, response time alone reveals who has an account.
_dummy_hash = None


class InvalidToken(Exception):
    """The access token is missing, malformed, expired or wrongly signed."""


def hash_password(password):
    return _hasher.hash(password)


def verify_password(password, stored_hash):
    try:
        return _hasher.verify(stored_hash, password)
    except (Argon2Error, InvalidHashError):
        return False


def verify_against_dummy(password):
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password(secrets.token_hex(16))
    verify_password(password, _dummy_hash)


def require_jwt_secret():
    """Called at startup. Without a real secret anyone could forge a session, so the server
    refuses to run rather than falling back to something guessable."""
    if len(os.environ.get("VERITY_JWT_SECRET", "")) < _MIN_SECRET_LENGTH:
        raise RuntimeError(
            f"VERITY_JWT_SECRET must be set to at least {_MIN_SECRET_LENGTH} characters"
        )


def create_access_token(user_id):
    # Carries who the caller is and nothing about what they can reach. Membership is read
    # from the database per request, so removing someone takes effect immediately.
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "iss": _ISSUER,
            "sub": user_id,
            "iat": now,
            "exp": now + timedelta(seconds=ACCESS_TOKEN_SECONDS),
        },
        os.environ["VERITY_JWT_SECRET"],
        algorithm=_ALGORITHM,
    )


def decode_access_token(token):
    try:
        claims = jwt.decode(
            token,
            os.environ["VERITY_JWT_SECRET"],
            algorithms=[_ALGORITHM],
            issuer=_ISSUER,
            options={"require": ["exp", "sub", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from exc
    return claims["sub"]


def hash_token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def new_opaque_token():
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)
