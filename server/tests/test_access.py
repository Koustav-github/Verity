import pytest
from fastapi import HTTPException

from accounts.access import Access
from fake_accounts import FakeAccountStore


class FakeMetadata:
    def __init__(self, versions=None, models=None):
        self.versions = versions or {}
        self.models = models or {}

    def find_model_version(self, *, model_version_id):
        return self.versions.get(model_version_id)

    def find_model_by_id(self, *, model_id):
        return self.models.get(model_id)


@pytest.fixture
def setup():
    accounts = FakeAccountStore()
    alice = accounts.create_user(email="alice@example.com", full_name="Alice", password_hash="x")
    bob = accounts.create_user(email="bob@example.com", full_name="Bob", password_hash="x")
    workspace = accounts.create_workspace(name="Acme", slug="acme-1", owner_id=alice["id"])
    accounts.add_member(workspace_id=workspace["id"], user_id=bob["id"], role="member")
    outsider = accounts.create_user(email="o@example.com", full_name="O", password_hash="x")
    metadata = FakeMetadata(
        versions={"mv_1": {"id": "mv_1", "workspace_id": workspace["id"]}},
        models={"mdl_1": {"id": "mdl_1", "workspace_id": workspace["id"]}},
    )
    return accounts, metadata, alice, bob, outsider, workspace


def _access(setup, user):
    accounts, metadata, *_ = setup
    return Access(user=user, accounts=accounts, metadata_store=metadata)


def _assert_status(status, fn, *args):
    with pytest.raises(HTTPException) as caught:
        fn(*args)
    assert caught.value.status_code == status


def test_a_member_reaches_the_workspace_and_sees_their_role(setup):
    _, _, _, bob, _, _ = setup

    assert _access(setup, bob).workspace("acme-1")["role"] == "member"


def test_an_outsider_gets_404_on_the_workspace(setup):
    _, _, _, _, outsider, _ = setup

    _assert_status(404, _access(setup, outsider).workspace, "acme-1")


def test_owned_workspace_is_403_for_a_member_and_404_for_an_outsider(setup):
    _, _, alice, bob, outsider, _ = setup

    assert _access(setup, alice).owned_workspace("acme-1")["role"] == "owner"
    _assert_status(403, _access(setup, bob).owned_workspace, "acme-1")
    _assert_status(404, _access(setup, outsider).owned_workspace, "acme-1")


def test_version_of_a_foreign_workspace_is_404(setup):
    _, _, _, bob, outsider, _ = setup

    assert _access(setup, bob).version("mv_1")["id"] == "mv_1"
    _assert_status(404, _access(setup, outsider).version, "mv_1")


def test_unknown_version_and_foreign_version_look_the_same(setup):
    _, _, _, _, outsider, _ = setup
    access = _access(setup, outsider)

    with pytest.raises(HTTPException) as foreign:
        access.version("mv_1")
    with pytest.raises(HTTPException) as unknown:
        access.version("mv_nope")

    assert foreign.value.status_code == unknown.value.status_code == 404
    assert foreign.value.detail == unknown.value.detail


def test_model_of_a_foreign_workspace_is_404(setup):
    _, _, _, bob, outsider, _ = setup

    assert _access(setup, bob).model("mdl_1")["id"] == "mdl_1"
    _assert_status(404, _access(setup, outsider).model, "mdl_1")
