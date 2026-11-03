import importlib

import httpx
import pytest


class _NoAuth(httpx.Auth):
    def auth_flow(self, request):
        yield request


@pytest.fixture(autouse=True)
def _no_real_session(monkeypatch):
    """Tests about what gets uploaded don't need a login, and must never read the real
    credentials file of whoever runs them. Sessions themselves are covered by test_auth.py."""
    # By module object: on the package, `verity.monitor` is the function, not this module.
    for name in ("verity.transport", "verity.monitor"):
        monkeypatch.setattr(importlib.import_module(name), "SessionAuth", lambda endpoint: _NoAuth())
