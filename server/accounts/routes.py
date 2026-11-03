import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, StringConstraints

from accounts import security
from accounts.deps import get_account_store, get_current_user, get_mailer, get_rate_limiter

logger = logging.getLogger("verity.auth")

router = APIRouter()

REFRESH_COOKIE = "verity_refresh"
REFRESH_TOKEN_DAYS = 30
VERIFY_TOKEN_HOURS = 24
RESET_TOKEN_HOURS = 1
# Two tabs, or two SDK processes, can legitimately send the same refresh token at once. Inside
# this window a repeat is treated as that race rather than as a stolen token.
REFRESH_RACE_GRACE_SECONDS = 10

RATE_WINDOW_SECONDS = 15 * 60
RATE_LIMIT_PER_IP = 30
RATE_LIMIT_PER_EMAIL = 10

Password = Annotated[str, Field(min_length=10, max_length=128)]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
# Bounds what a single request can make Argon2 chew on. A password over the limit can't be
# one that was ever accepted at signup, so it isn't worth hashing.
LoginPassword = Annotated[str, Field(max_length=128)]

_CHECK_EMAIL = {"status": "check_email"}


class SignupBody(BaseModel):
    full_name: FullName
    email: EmailStr
    password: Password
    next: str | None = None


class TokenBody(BaseModel):
    token: str


class EmailBody(BaseModel):
    email: EmailStr
    next: str | None = None


class LoginBody(BaseModel):
    email: EmailStr
    password: LoginPassword
    client: Literal["sdk"] | None = None


class RefreshBody(BaseModel):
    refresh_token: str | None = None
    client: Literal["sdk"] | None = None


class ResetBody(BaseModel):
    token: str
    password: Password


def safe_next(value):
    """Only a path on this site. Anything else in a login or verification link is someone
    trying to use our domain to send a person elsewhere."""
    if not value or not value.startswith("/") or value.startswith("//"):
        return None
    if "\\" in value or any(ord(ch) < 0x20 for ch in value):
        return None
    return value


def public_user(user):
    return {
        "id": user["id"],
        "email": user["email"],
        "full_name": user["full_name"],
        "email_verified_at": user.get("email_verified_at"),
    }


def _error(status, code, message):
    return HTTPException(status, detail={"code": code, "message": message})


def _from_now(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def _is_past(timestamp, *, by_seconds=0):
    moment = datetime.fromisoformat(timestamp)
    return moment + timedelta(seconds=by_seconds) <= datetime.now(timezone.utc)


def _limit(request, limiter, route, email=None):
    host = request.client.host if request.client else "unknown"
    allowed = limiter.hit(
        f"{route}:ip:{host}", limit=RATE_LIMIT_PER_IP, window=RATE_WINDOW_SECONDS
    )
    if allowed and email is not None:
        allowed = limiter.hit(
            f"{route}:email:{email.lower()}",
            limit=RATE_LIMIT_PER_EMAIL,
            window=RATE_WINDOW_SECONDS,
        )
    if not allowed:
        raise _error(429, "rate_limited", "Too many attempts. Please wait a few minutes.")


def _web_link(path, **params):
    base = os.environ.get("VERITY_WEB_URL", "http://localhost:3000").rstrip("/")
    query = urlencode({key: value for key, value in params.items() if value})
    return f"{base}{path}?{query}"


def _send(mailer, *, to, subject, body):
    """A failed send is reported rather than hidden. Telling someone to check their inbox when
    nothing is coming leaves them stuck with no way of knowing why."""
    try:
        mailer(to=to, subject=subject, body=body)
    except Exception:
        logger.exception("could not send %r email", subject)
        raise _error(
            503, "email_failed", "We couldn't send the email. Please try again shortly."
        ) from None


def _send_verification(accounts, mailer, user, next_path):
    raw, token_hash = security.new_opaque_token()
    accounts.save_email_token(
        user_id=user["id"],
        purpose="verify",
        token_hash=token_hash,
        expires_at=_from_now(hours=VERIFY_TOKEN_HOURS),
    )
    link = _web_link("/verify", token=raw, next=safe_next(next_path))
    _send(
        mailer,
        to=user["email"],
        subject="Verify your Verity email",
        body=(
            f"Hi {user['full_name']},\n\n"
            f"Confirm this email address to finish creating your Verity account:\n\n{link}\n\n"
            f"This link lasts {VERIFY_TOKEN_HOURS} hours. "
            "If you didn't sign up, you can ignore this email."
        ),
    )


def _session_response(accounts, response, user, *, family_id=None, client=None):
    raw, token_hash = security.new_opaque_token()
    accounts.save_refresh_token(
        user_id=user["id"],
        family_id=family_id or f"fam_{uuid.uuid4().hex}",
        token_hash=token_hash,
        expires_at=_from_now(days=REFRESH_TOKEN_DAYS),
    )
    body = {
        "access_token": security.create_access_token(user["id"]),
        "token_type": "bearer",
        "expires_in": security.ACCESS_TOKEN_SECONDS,
        "user": public_user(user),
    }
    if client == "sdk":
        # A script has no cookie jar. It keeps this in its own credentials file instead.
        body["refresh_token"] = raw
    else:
        response.set_cookie(
            REFRESH_COOKIE,
            raw,
            max_age=REFRESH_TOKEN_DAYS * 24 * 60 * 60,
            path="/auth",
            httponly=True,
            samesite="lax",
            secure=os.environ.get("VERITY_COOKIE_SECURE", "true") != "false",
        )
    return body


@router.post("/auth/signup", status_code=202)
def signup(
    body: SignupBody,
    request: Request,
    accounts=Depends(get_account_store),
    mailer=Depends(get_mailer),
    limiter=Depends(get_rate_limiter),
):
    _limit(request, limiter, "signup", body.email)
    # Hashed before the lookup so an existing email doesn't answer noticeably faster.
    password_hash = security.hash_password(body.password)

    user = accounts.find_user_by_email(email=body.email)
    if user is None:
        try:
            user = accounts.create_user(
                email=body.email, full_name=body.full_name, password_hash=password_hash
            )
        except Exception:
            # Two signups racing on one email: the unique constraint settles it, and this
            # request carries on as the one that lost.
            user = accounts.find_user_by_email(email=body.email)
            if user is None:
                raise
    elif user.get("email_verified_at"):
        _send(
            mailer,
            to=user["email"],
            subject="You already have a Verity account",
            body=(
                f"Hi {user['full_name']},\n\n"
                "Someone tried to sign up with this email, but it already has an account. "
                "If that was you, log in, or reset your password if you've forgotten it:\n\n"
                f"{_web_link('/forgot-password')}\n\n"
                "If it wasn't you, nothing has changed and you can ignore this email."
            ),
        )
        return _CHECK_EMAIL

    _send_verification(accounts, mailer, user, body.next)
    return _CHECK_EMAIL


@router.post("/auth/verify")
def verify(
    body: TokenBody,
    request: Request,
    accounts=Depends(get_account_store),
    limiter=Depends(get_rate_limiter),
):
    _limit(request, limiter, "verify")
    token = accounts.find_email_token(token_hash=security.hash_token(body.token), purpose="verify")
    if token is None:
        raise _error(400, "invalid_token", "This verification link isn't valid.")

    user = accounts.find_user(user_id=token["user_id"])
    # Checked before expiry: someone clicking an old link for an account that is already fine
    # should be told to log in, not that something went wrong.
    if user.get("email_verified_at"):
        return {"already_verified": True}
    if _is_past(token["expires_at"]):
        raise _error(400, "token_expired", "This verification link has expired.")
    if not accounts.consume_email_token(token_id=token["id"]):
        return {"already_verified": True}

    accounts.mark_email_verified(user_id=user["id"])
    return {"already_verified": False}


@router.post("/auth/resend-verification", status_code=202)
def resend_verification(
    body: EmailBody,
    request: Request,
    accounts=Depends(get_account_store),
    mailer=Depends(get_mailer),
    limiter=Depends(get_rate_limiter),
):
    _limit(request, limiter, "resend", body.email)
    user = accounts.find_user_by_email(email=body.email)
    if user is not None and not user.get("email_verified_at"):
        _send_verification(accounts, mailer, user, body.next)
    return _CHECK_EMAIL


@router.post("/auth/login")
def login(
    body: LoginBody,
    request: Request,
    response: Response,
    accounts=Depends(get_account_store),
    limiter=Depends(get_rate_limiter),
):
    _limit(request, limiter, "login", body.email)
    user = accounts.find_user_by_email(email=body.email)
    if user is None:
        security.verify_against_dummy(body.password)
        valid = False
    else:
        valid = security.verify_password(body.password, user["password_hash"])
    if not valid:
        raise _error(401, "invalid_credentials", "Wrong email or password.")
    # Only after the password checked out, so this can't be used to probe who has signed up.
    if not user.get("email_verified_at"):
        raise _error(403, "email_not_verified", "Verify your email before logging in.")

    return _session_response(accounts, response, user, client=body.client)


@router.post("/auth/refresh")
def refresh(
    request: Request,
    response: Response,
    body: RefreshBody | None = None,
    cookie_token: str | None = Cookie(None, alias=REFRESH_COOKIE),
    accounts=Depends(get_account_store),
    limiter=Depends(get_rate_limiter),
):
    _limit(request, limiter, "refresh")
    expired = _error(401, "session_expired", "Your session has ended. Log in again.")

    raw = (body.refresh_token if body else None) or cookie_token
    if not raw:
        raise expired
    token = accounts.find_refresh_token(token_hash=security.hash_token(raw))
    if token is None or _is_past(token["expires_at"]):
        raise expired

    if token["revoked_at"] is not None:
        recently_rotated = not _is_past(token["revoked_at"], by_seconds=REFRESH_RACE_GRACE_SECONDS)
        # A family with nothing live left was ended on purpose, by logout or a password reset.
        # Grace is for two callers racing a rotation, not for undoing that.
        if not (recently_rotated and accounts.family_has_live_token(family_id=token["family_id"])):
            # Replayed after rotation means two parties hold this session. There's no telling
            # which is the real one, so both have to log in again.
            accounts.revoke_refresh_family(family_id=token["family_id"])
            raise expired
    else:
        accounts.revoke_refresh_token(token_id=token["id"])

    user = accounts.find_user(user_id=token["user_id"])
    if user is None:
        raise expired
    return _session_response(
        accounts,
        response,
        user,
        family_id=token["family_id"],
        client=body.client if body else None,
    )


@router.post("/auth/logout")
def logout(
    response: Response,
    body: RefreshBody | None = None,
    cookie_token: str | None = Cookie(None, alias=REFRESH_COOKIE),
    accounts=Depends(get_account_store),
):
    raw = (body.refresh_token if body else None) or cookie_token
    if raw:
        token = accounts.find_refresh_token(token_hash=security.hash_token(raw))
        if token is not None:
            accounts.revoke_refresh_family(family_id=token["family_id"])
    response.delete_cookie(REFRESH_COOKIE, path="/auth")
    return {"status": "logged_out"}


@router.post("/auth/forgot-password", status_code=202)
def forgot_password(
    body: EmailBody,
    request: Request,
    accounts=Depends(get_account_store),
    mailer=Depends(get_mailer),
    limiter=Depends(get_rate_limiter),
):
    _limit(request, limiter, "forgot", body.email)
    user = accounts.find_user_by_email(email=body.email)
    if user is not None:
        raw, token_hash = security.new_opaque_token()
        accounts.save_email_token(
            user_id=user["id"],
            purpose="reset",
            token_hash=token_hash,
            expires_at=_from_now(hours=RESET_TOKEN_HOURS),
        )
        _send(
            mailer,
            to=user["email"],
            subject="Reset your Verity password",
            body=(
                f"Hi {user['full_name']},\n\n"
                f"Use this link to choose a new password:\n\n{_web_link('/reset-password', token=raw)}\n\n"
                "It lasts one hour and works once. If you didn't ask for this, you can ignore "
                "this email and your password won't change."
            ),
        )
    return _CHECK_EMAIL


@router.post("/auth/reset-password")
def reset_password(
    body: ResetBody,
    request: Request,
    accounts=Depends(get_account_store),
    limiter=Depends(get_rate_limiter),
):
    _limit(request, limiter, "reset")
    invalid = _error(400, "invalid_token", "This reset link isn't valid. Request a new one.")
    token = accounts.find_email_token(token_hash=security.hash_token(body.token), purpose="reset")
    if token is None or token.get("used_at"):
        raise invalid
    if _is_past(token["expires_at"]):
        raise _error(400, "token_expired", "This reset link has expired. Request a new one.")
    if not accounts.consume_email_token(token_id=token["id"]):
        raise invalid

    user_id = token["user_id"]
    accounts.update_password(user_id=user_id, password_hash=security.hash_password(body.password))
    # Receiving this link proves the same thing a verification link does.
    if not accounts.find_user(user_id=user_id).get("email_verified_at"):
        accounts.mark_email_verified(user_id=user_id)
    # A reset is often because someone else got in. Whatever sessions exist end here.
    accounts.revoke_all_refresh_tokens(user_id=user_id)
    return {"status": "password_reset"}


@router.get("/me")
def me(user=Depends(get_current_user), accounts=Depends(get_account_store)):
    return {
        "user": public_user(user),
        "workspaces": accounts.list_workspaces_for_user(user_id=user["id"]),
    }
