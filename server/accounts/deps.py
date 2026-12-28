from functools import lru_cache

from fastapi import Depends, Header, HTTPException

from accounts import security
from accounts.ratelimit import SlidingWindowLimiter
from accounts.store import SupabaseAccountStore
from email_delivery import send_email
from storage.models.supabase import SupabaseMetadataStore


@lru_cache
def get_account_store():
    return SupabaseAccountStore()


@lru_cache
def get_metadata_store():
    return SupabaseMetadataStore()


@lru_cache
def get_rate_limiter():
    return SlidingWindowLimiter()


def get_mailer():
    return send_email


def _unauthorized():
    return HTTPException(
        401,
        detail={"code": "not_authenticated", "message": "Log in to continue."},
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    authorization: str | None = Header(None),
    accounts=Depends(get_account_store),
):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise _unauthorized()
    try:
        user_id, sessions_revoked_at = security.read_access_token(token)
    except security.InvalidToken:
        raise _unauthorized() from None

    # Read on every request so a deleted account stops working straight away, rather than
    # when its token happens to expire.
    user = accounts.find_user(user_id=user_id)
    if user is None or user.get("email_verified_at") is None:
        raise _unauthorized()
    if user.get("sessions_revoked_at") != sessions_revoked_at:
        raise _unauthorized()
    return user
