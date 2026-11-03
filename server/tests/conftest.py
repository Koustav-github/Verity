import os

import pytest


class AllowAll:
    """Stands in for accounts.access.Access in tests about what a route does once the caller
    is allowed in. What decides whether they are allowed is covered by test_access.py,
    test_workspace_routes.py and test_route_auth.py."""

    user = {"id": "usr_test", "email": "test@example.com", "full_name": "Test"}

    def workspace(self, slug):
        return {"id": "ws_test", "slug": slug, "role": "owner", "deploy_enabled": True}

    def owned_workspace(self, slug):
        return self.workspace(slug)

    def workspace_by_id(self, workspace_id):
        return {"id": workspace_id, "slug": "test", "role": "owner", "deploy_enabled": True}

    def owned_workspace_by_id(self, workspace_id):
        return self.workspace_by_id(workspace_id)

    def version(self, model_version_id):
        return {"id": model_version_id, "workspace_id": "ws_test"}

    def model(self, model_id):
        return {"id": model_id, "workspace_id": "ws_test"}


@pytest.fixture
def as_member():
    from accounts.access import get_access
    from main import app

    app.dependency_overrides[get_access] = AllowAll
    yield
    app.dependency_overrides.pop(get_access, None)


def pytest_runtest_setup(item):
    """Skip daemon-dependent tests when there is no daemon, and skip real-AWS tests
    unless explicitly opted into — keeps the default suite offline, fast, and free.
    """
    if "docker" not in item.keywords and "aws" not in item.keywords:
        return
    if "docker" in item.keywords:
        try:
            import docker

            docker.from_env().ping()
        except Exception as exc:  # noqa: BLE001 - any failure to reach the daemon is a skip
            pytest.skip(f"docker daemon unavailable: {type(exc).__name__}")

    if "aws" in item.keywords and os.environ.get("VERITY_RUN_FARGATE_LIVE_TEST") != "1":
        pytest.skip("set VERITY_RUN_FARGATE_LIVE_TEST=1 to run this against real AWS")
