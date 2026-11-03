"""Fails the build when a route is reachable without logging in, so that a new route is
protected by default rather than by someone remembering to."""

import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import main
from accounts.deps import get_account_store, get_mailer, get_metadata_store, get_rate_limiter
from accounts.ratelimit import SlidingWindowLimiter
from fake_accounts import FakeAccountStore

PUBLIC = {
    ("POST", "/auth/signup"),
    ("POST", "/auth/verify"),
    ("POST", "/auth/resend-verification"),
    ("POST", "/auth/login"),
    ("POST", "/auth/refresh"),
    ("POST", "/auth/logout"),
    ("POST", "/auth/forgot-password"),
    ("POST", "/auth/reset-password"),
    # The token in the path is the credential, and all it shows is who is inviting you where.
    ("GET", "/invites/{token}"),
}


def _walk(routes):
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):
            # FastAPI keeps an included router as one wrapped entry, not as its routes.
            yield from _walk(route.original_router.routes)


def _api_routes():
    for route in _walk(main.app.routes):
        for method in route.methods:
            yield method, route


def _param_names(dependant):
    params = (
        dependant.path_params
        + dependant.query_params
        + dependant.cookie_params
        + dependant.body_params
    )
    names = {param.name for param in params}
    for sub in dependant.dependencies:
        names |= _param_names(sub)
    return names


def _protected_routes():
    return [
        (method, route.path) for method, route in _api_routes() if (method, route.path) not in PUBLIC
    ]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("VERITY_JWT_SECRET", "s" * 40)
    # Nothing may reach a real service. Each of these would only be used past the auth check.
    overrides = {
        get_account_store: FakeAccountStore,
        get_metadata_store: lambda: None,
        get_mailer: lambda: None,
        get_rate_limiter: SlidingWindowLimiter,
        main.get_blob_store: lambda: None,
        main.get_build_artifact: lambda: None,
        main.get_telemetry_sink: lambda: None,
        main.get_systemic_check: lambda: None,
        main.get_quality_check: lambda: None,
        main.get_predict_transport: lambda: None,
        main.get_container_liveness: lambda: None,
        main.get_redeploy: lambda: None,
    }
    main.app.dependency_overrides.update(overrides)
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_the_guard_sees_every_route_the_app_serves():
    # This walk leans on FastAPI internals. If an upgrade changes them, routes would silently
    # stop being checked, which is the failure this file exists to prevent.
    seen = {(method, route.path) for method, route in _api_routes()}
    served = {
        (method.upper(), path)
        for path, methods in main.app.openapi()["paths"].items()
        for method in methods
    }

    assert served <= seen
    assert len(seen) > 20


def test_the_public_list_only_names_routes_that_exist():
    existing = {(method, route.path) for method, route in _api_routes()}

    assert PUBLIC <= existing


@pytest.mark.parametrize("method,path", _protected_routes())
def test_every_route_requires_a_token_except_the_allowlist(client, method, path):
    url = re.sub(r"\{[^}]+\}", "placeholder", path)

    response = client.request(method, url)

    assert response.status_code == 401, f"{method} {path} answered without a token"


@pytest.mark.parametrize("method,path", _protected_routes())
def test_an_invalid_token_is_rejected_everywhere(client, method, path):
    url = re.sub(r"\{[^}]+\}", "placeholder", path)

    response = client.request(method, url, headers={"Authorization": "Bearer forged"})

    assert response.status_code == 401, f"{method} {path} accepted a forged token"


def test_no_route_accepts_user_id_as_input():
    offenders = []
    for method, route in _api_routes():
        # The one exception: which member to remove. It names a target, never the caller.
        if route.path == "/workspaces/{slug}/members/{user_id}":
            continue
        if "user_id" in _param_names(route.dependant):
            offenders.append(f"{method} {route.path}")

    assert offenders == []
