import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Request, Response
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
# Far higher, because every page load refreshes and an office can share an address. Hitting a
# limit here looks to the person like being logged out for no reason.
REFRESH_LIMIT_PER_IP = 600
# Failed logins only, so using the product never counts against anyone. One address guessing
# at one account is stopped quickly. The per-email cap is far higher because it's what a
# stranger could otherwise use to lock someone out of their own account on purpose.
LOGIN_FAILURES_PER_IP = 30
LOGIN_FAILURES_PER_EMAIL_AND_IP = 10
LOGIN_FAILURES_PER_EMAIL = 100

Password = Annotated[str, Field(min_length=10, max_length=128)]
FullName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
# Bounds what a single request can make Argon2 chew on. A password over the limit can't be
# one that was ever accepted at signup, so it isn't worth hashing.
LoginPassword = Annotated[str, Field(max_length=128)]

_CHECK_EMAIL = {"status": "check_email"}


class SignupBody(BaseModel):
    full_name: FullName
    email: EmailStr
    password: Password
    next: str | None = None


class VerifyBody(BaseModel):
    token: str
    password: LoginPassword


class EmailBody(BaseModel):
    email: EmailStr


class ResendBody(BaseModel):
    email: EmailStr
    password: Password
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
    allowed = limiter.hit(
        f"{route}:ip:{_client_host(request)}", limit=RATE_LIMIT_PER_IP, window=RATE_WINDOW_SECONDS
    )
    if allowed and email is not None:
        allowed = limiter.hit(
            f"{route}:email:{email.lower()}",
            limit=RATE_LIMIT_PER_EMAIL,
            window=RATE_WINDOW_SECONDS,
        )
    if not allowed:
        raise _error(429, "rate_limited", "Too many attempts. Please wait a few minutes.")


def _client_host(request):
    return request.client.host if request.client else "unknown"


def _login_limits(request, email):
    host, email = _client_host(request), email.lower()
    return [
        (f"login:ip:{host}", LOGIN_FAILURES_PER_IP),
        (f"login:email-ip:{email}:{host}", LOGIN_FAILURES_PER_EMAIL_AND_IP),
        (f"login:email:{email}", LOGIN_FAILURES_PER_EMAIL),
    ]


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


def _send_verification(accounts, mailer, *, user, password_hash, full_name, next_path):
    """The link carries the credentials of the signup that asked for it, and only works for
    someone who can present that password.

    Anyone can sign up with someone else's address, and nothing about them is proven until the
    link is used. Applying a password on the click alone would let an attacker choose the
    password on a link the victim then opens. Needing both means an attacker has the password
    but never the link, and the victim has the link but not the attacker's password.
    """
    raw, token_hash = security.new_opaque_token()
    accounts.save_email_token(
        user_id=user["id"],
        purpose="verify",
        token_hash=token_hash,
        expires_at=_from_now(hours=VERIFY_TOKEN_HOURS),
        pending_password_hash=password_hash,
        pending_full_name=full_name,
    )
    link = _web_link("/verify", token=raw, next=safe_next(next_path))
    # No name here or in the reset email. It came from an unverified form, and including it
    # would let anyone put their own words in an email from us to someone else's inbox.
    _send(
        mailer,
        to=user["email"],
        subject="Verify your Verity email",
        body=(
            "Hello,\n\n"
            f"Confirm this email address to finish creating your Verity account:\n\n{link}\n\n"
            f"This link lasts {VERIFY_TOKEN_HOURS} hours. "
            "If you didn't sign up, you can ignore this email."
        ),
    )


def _session_response(accounts, response, user, *, ended, family_id=None, client=None):
    """Start or continue a session for `user`, the row the caller checked. Raises `ended` if a
    password reset overtook the request."""
    family_id = family_id or f"fam_{uuid.uuid4().hex}"
    raw, token_hash = security.new_opaque_token()
    accounts.save_refresh_token(
        user_id=user["id"],
        family_id=family_id,
        token_hash=token_hash,
        expires_at=_from_now(days=REFRESH_TOKEN_DAYS),
        user_sessions_revoked_at=user.get("sessions_revoked_at"),
    )
    # These writes can't share a transaction, so a password reset could land between the caller's
    # checks and the insert just made, and "every session ends here" would miss this one.
    latest = accounts.find_user(user_id=user["id"])
    if latest is None or any(
        latest.get(field) != user.get(field) for field in ("password_hash", "sessions_revoked_at")
    ):
        accounts.revoke_refresh_family(family_id=family_id)
        raise ended
    body = {
        "access_token": security.create_access_token(user["id"], user.get("sessions_revoked_at")),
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
                "Hello,\n\n"
                "Someone tried to sign up with this email, but it already has an account. "
                "If that was you, log in, or reset your password if you've forgotten it:\n\n"
                f"{_web_link('/forgot-password')}\n\n"
                "If it wasn't you, nothing has changed and you can ignore this email."
            ),
        )
        return _CHECK_EMAIL

    _send_verification(
        accounts,
        mailer,
        user=user,
        password_hash=password_hash,
        full_name=body.full_name,
        next_path=body.next,
    )
    return _CHECK_EMAIL


@router.post("/auth/verify")
def verify(
    body: VerifyBody,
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
    pending = token.get("pending_password_hash")
    if not pending or not security.verify_password(body.password, pending):
        raise _error(
            401,
            "password_mismatch",
            "That isn't the password chosen for this link. Enter the one you signed up with, or "
            "use the email from your most recent signup.",
        )
    if not accounts.consume_email_token(token_id=token["id"]):
        return {"already_verified": True}

    accounts.mark_email_verified(
        user_id=user["id"],
        password_hash=token.get("pending_password_hash"),
        full_name=token.get("pending_full_name"),
    )
    # Returned so the page can log them straight in with the password they just typed.
    return {"already_verified": False, "email": user["email"]}


def _resend_work(accounts, mailer, email, password_hash, next_path):
    try:
        user = accounts.find_user_by_email(email=email)
        if user is not None and not user.get("email_verified_at"):
            _send_verification(
                accounts,
                mailer,
                user=user,
                password_hash=password_hash,
                full_name=None,
                next_path=next_path,
            )
    except Exception:
        logger.exception("could not resend a verification email")


@router.post("/auth/resend-verification", status_code=202)
def resend_verification(
    body: ResendBody,
    request: Request,
    background: BackgroundTasks,
    accounts=Depends(get_account_store),
    mailer=Depends(get_mailer),
    limiter=Depends(get_rate_limiter),
):
    """Takes a password because the new link needs one to require, for the same reason signup's
    does. The work happens after responding, so neither the time taken nor a failed send
    reveals whether this email has an account."""
    _limit(request, limiter, "resend", body.email)
    password_hash = security.hash_password(body.password)
    background.add_task(_resend_work, accounts, mailer, body.email, password_hash, body.next)
    return _CHECK_EMAIL


@router.post("/auth/login")
def login(
    body: LoginBody,
    request: Request,
    response: Response,
    accounts=Depends(get_account_store),
    limiter=Depends(get_rate_limiter),
):
    limits = _login_limits(request, body.email)
    # Reserved before the password check, which is slow enough that parallel requests would
    # otherwise all get through while none had been counted yet. Handed back on success.
    if not limiter.reserve(limits, window=RATE_WINDOW_SECONDS):
        raise _error(429, "rate_limited", "Too many attempts. Please wait a few minutes.")

    user = accounts.find_user_by_email(email=body.email)
    if user is None:
        security.verify_against_dummy(body.password)
        valid = False
    else:
        valid = security.verify_password(body.password, user["password_hash"])
    invalid = _error(401, "invalid_credentials", "Wrong email or password.")
    if not valid:
        raise invalid
    limiter.release(limits)
    # Only after the password checked out, so this can't be used to probe who has signed up.
    if not user.get("email_verified_at"):
        raise _error(403, "email_not_verified", "Verify your email before logging in.")

    return _session_response(accounts, response, user, ended=invalid, client=body.client)


@router.post("/auth/refresh")
def refresh(
    request: Request,
    response: Response,
    body: RefreshBody | None = None,
    cookie_token: str | None = Cookie(None, alias=REFRESH_COOKIE),
    accounts=Depends(get_account_store),
    limiter=Depends(get_rate_limiter),
):
    if not limiter.hit(
        f"refresh:ip:{_client_host(request)}", limit=REFRESH_LIMIT_PER_IP, window=RATE_WINDOW_SECONDS
    ):
        raise _error(429, "rate_limited", "Too many attempts. Please wait a few minutes.")
    expired = _error(401, "session_expired", "Your session has ended. Log in again.")

    token_from_body = body.refresh_token if body else None
    raw = token_from_body or cookie_token
    if not raw:
        raise expired
    token = accounts.find_refresh_token(token_hash=security.hash_token(raw))
    if token is None or _is_past(token["expires_at"]):
        raise expired
    user = accounts.find_user(user_id=token["user_id"])
    if user is None:
        raise expired
    # Matched against the reset it was issued under rather than relying on revoked_at, because the
    # copy of the token read above may predate a reset that has since landed.
    if token.get("user_sessions_revoked_at") != user.get("sessions_revoked_at"):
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

    return _session_response(
        accounts,
        response,
        user,
        ended=expired,
        family_id=token["family_id"],
        # Only a caller that already held the token gets it back in readable form. A browser's
        # token lives in an HttpOnly cookie precisely so page script can't read it, and asking
        # for "sdk" here must not hand it over.
        client=body.client if token_from_body else None,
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


def _reset_work(accounts, mailer, email):
    try:
        user = accounts.find_user_by_email(email=email)
        if user is None:
            return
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
                "Hello,\n\n"
                f"Use this link to choose a new password:\n\n{_web_link('/reset-password', token=raw)}\n\n"
                "It lasts one hour and works once. If you didn't ask for this, you can ignore "
                "this email and your password won't change."
            ),
        )
    except Exception:
        logger.exception("could not send a password reset email")


@router.post("/auth/forgot-password", status_code=202)
def forgot_password(
    body: EmailBody,
    request: Request,
    background: BackgroundTasks,
    accounts=Depends(get_account_store),
    mailer=Depends(get_mailer),
    limiter=Depends(get_rate_limiter),
):
    """The work happens after responding, so neither the time taken nor a failed send reveals
    whether this email has an account."""
    _limit(request, limiter, "forgot", body.email)
    background.add_task(_reset_work, accounts, mailer, body.email)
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
    # Slow, so it comes before anything another reset could race with.
    password_hash = security.hash_password(body.password)
    token = accounts.find_email_token(token_hash=security.hash_token(body.token), purpose="reset")
    if token is None or token.get("used_at"):
        raise invalid
    if _is_past(token["expires_at"]):
        raise _error(400, "token_expired", "This reset link has expired. Request a new one.")
    if not accounts.consume_email_token(token_id=token["id"]):
        raise invalid

    user_id = token["user_id"]
    user = accounts.find_user(user_id=user_id)
    # Read after the link is used up, so another reset that finished first is always seen.
    if user is None or security.issued_before_reset(
        user, datetime.fromisoformat(token["created_at"])
    ):
        raise invalid
    # Receiving this link proves the same thing a verification link does. A reset is often
    # because someone else got in, so whatever sessions exist end here too.
    if not accounts.reset_password(
        user_id=user_id,
        password_hash=password_hash,
        last_reset=user.get("sessions_revoked_at"),
        verify_email=not user.get("email_verified_at"),
    ):
        raise invalid
    # Any other link still in an inbox would let whoever holds it undo this reset.
    accounts.end_reset_links(user_id=user_id)
    return {"status": "password_reset"}


@router.get("/me")
def me(user=Depends(get_current_user), accounts=Depends(get_account_store)):
    return {
        "user": public_user(user),
        "workspaces": accounts.list_workspaces_for_user(user_id=user["id"]),
    }
