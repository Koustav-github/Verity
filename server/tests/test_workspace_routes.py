from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from accounts import security
from accounts.deps import get_account_store, get_metadata_store
from accounts.entitlements import can_deploy
from accounts.workspace_routes import make_slug
from fake_accounts import FakeAccountStore
from main import app


class FakeMetadata:
    def __init__(self):
        self.versions = {}
        self.models = {}

    def find_model_version(self, *, model_version_id):
        return self.versions.get(model_version_id)

    def find_model_by_id(self, *, model_id):
        return self.models.get(model_id)


class World:
    """Real tokens and real membership checks, against in-memory rows."""

    def __init__(self, store, http):
        self.store = store
        self.http = http

    def user(self, name):
        row = self.store.create_user(
            email=f"{name}@example.com", full_name=name.title(), password_hash="unused"
        )
        self.store.mark_email_verified(user_id=row["id"])
        return row["id"]

    def as_user(self, user_id):
        return {"Authorization": f"Bearer {security.create_access_token(user_id)}"}

    def workspace(self, owner, name="Acme ML"):
        response = self.http.post("/workspaces", json={"name": name}, headers=self.as_user(owner))
        assert response.status_code == 201
        return response.json()

    def invite(self, owner, slug):
        response = self.http.post(f"/workspaces/{slug}/invites", headers=self.as_user(owner))
        assert response.status_code == 201
        return response.json()


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setenv("VERITY_JWT_SECRET", "s" * 40)
    monkeypatch.setenv("VERITY_WEB_URL", "https://app.example.com")
    store = FakeAccountStore()
    metadata = FakeMetadata()
    app.dependency_overrides[get_account_store] = lambda: store
    app.dependency_overrides[get_metadata_store] = lambda: metadata
    built = World(store, TestClient(app))
    built.metadata = metadata
    yield built
    app.dependency_overrides.clear()


def test_creating_a_workspace_makes_the_caller_owner(world):
    alice = world.user("alice")

    workspace = world.workspace(alice)

    assert workspace["role"] == "owner"
    assert workspace["name"] == "Acme ML"
    assert workspace["deploy_enabled"] is False
    assert world.store.find_membership(workspace_id=workspace["id"], user_id=alice)["role"] == "owner"


def test_creating_a_workspace_requires_a_real_name(world):
    alice = world.user("alice")

    response = world.http.post(
        "/workspaces", json={"name": "   "}, headers=world.as_user(alice)
    )

    assert response.status_code == 422


def test_slug_comes_from_the_name_with_a_random_suffix():
    first, second = make_slug("Acme ML!"), make_slug("Acme ML!")

    assert first.startswith("acme-ml-")
    assert first != second


@pytest.mark.parametrize("name", ["日本語のチーム", "!!!", "   "])
def test_slug_survives_a_name_with_nothing_usable_in_it(name):
    slug = make_slug(name)

    assert slug.startswith("workspace-")
    assert slug.isascii()


def test_workspace_list_shows_only_the_callers(world):
    alice, bob = world.user("alice"), world.user("bob")
    mine = world.workspace(alice, "Mine")
    world.workspace(bob, "Theirs")

    response = world.http.get("/workspaces", headers=world.as_user(alice))

    assert [w["id"] for w in response.json()["workspaces"]] == [mine["id"]]


def test_a_person_can_belong_to_many_workspaces(world):
    alice = world.user("alice")
    world.workspace(alice, "One")
    world.workspace(alice, "Two")

    response = world.http.get("/workspaces", headers=world.as_user(alice))

    assert len(response.json()["workspaces"]) == 2


def test_me_lists_workspaces_too(world):
    alice = world.user("alice")
    workspace = world.workspace(alice)

    response = world.http.get("/me", headers=world.as_user(alice))

    assert response.json()["workspaces"][0]["slug"] == workspace["slug"]


def test_a_non_member_gets_the_same_404_as_for_a_workspace_that_does_not_exist(world):
    alice, mallory = world.user("alice"), world.user("mallory")
    slug = world.workspace(alice)["slug"]

    real = world.http.get(f"/workspaces/{slug}", headers=world.as_user(mallory))
    fake = world.http.get("/workspaces/no-such-thing", headers=world.as_user(mallory))

    assert real.status_code == fake.status_code == 404
    assert real.json() == fake.json()
    assert world.http.get(
        f"/workspaces/{slug}/members", headers=world.as_user(mallory)
    ).status_code == 404


def test_workspace_routes_require_a_login(world):
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]

    assert world.http.get(f"/workspaces/{slug}").status_code == 401
    assert world.http.post("/workspaces", json={"name": "x"}).status_code == 401


def test_members_lists_names_and_never_password_hashes(world):
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]

    response = world.http.get(f"/workspaces/{slug}/members", headers=world.as_user(alice))

    assert response.json()["members"][0]["email"] == "alice@example.com"
    assert "password_hash" not in response.text


def _member(world, owner_id, slug, name="bob"):
    member_id = world.user(name)
    token = world.invite(owner_id, slug)["token"]
    accepted = world.http.post(f"/invites/{token}/accept", headers=world.as_user(member_id))
    assert accepted.status_code == 200
    return member_id


def test_only_the_owner_can_create_or_see_invites(world):
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]
    bob = _member(world, alice, slug)

    headers = world.as_user(bob)
    assert world.http.post(f"/workspaces/{slug}/invites", headers=headers).status_code == 403
    assert world.http.get(f"/workspaces/{slug}/invites", headers=headers).status_code == 403


def test_a_stranger_gets_404_not_403_on_invites(world):
    alice, mallory = world.user("alice"), world.user("mallory")
    slug = world.workspace(alice)["slug"]

    response = world.http.post(f"/workspaces/{slug}/invites", headers=world.as_user(mallory))

    assert response.status_code == 404


def test_invite_token_is_stored_hashed_and_shown_once(world):
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]

    invite = world.invite(alice, slug)

    assert invite["url"] == f"https://app.example.com/join/{invite['token']}"
    stored = world.store.invites[invite["id"]]
    assert stored["token_hash"] == security.hash_token(invite["token"])
    assert invite["token"] not in str(stored)

    listed = world.http.get(f"/workspaces/{slug}/invites", headers=world.as_user(alice))
    assert listed.json()["invites"][0]["id"] == invite["id"]
    assert invite["token"] not in listed.text
    assert "token_hash" not in listed.text


def test_invite_lasts_seven_days(world):
    alice = world.user("alice")
    invite = world.invite(alice, world.workspace(alice)["slug"])

    remaining = datetime.fromisoformat(invite["expires_at"]) - datetime.now(timezone.utc)
    assert timedelta(days=6, hours=23) < remaining <= timedelta(days=7)


def test_invite_preview_works_logged_out_and_shows_only_names(world):
    alice = world.user("alice")
    invite = world.invite(alice, world.workspace(alice, "Acme ML")["slug"])

    response = world.http.get(f"/invites/{invite['token']}")

    assert response.status_code == 200
    assert response.json() == {"workspace_name": "Acme ML", "invited_by": "Alice"}


def test_unknown_invite_is_404(world):
    assert world.http.get("/invites/made-up").status_code == 404


def test_expired_and_revoked_links_are_gone(world):
    alice, bob = world.user("alice"), world.user("bob")
    slug = world.workspace(alice)["slug"]
    expired, revoked = world.invite(alice, slug), world.invite(alice, slug)
    world.store.invites[expired["id"]]["expires_at"] = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    ).isoformat()
    deleted = world.http.delete(
        f"/workspaces/{slug}/invites/{revoked['id']}", headers=world.as_user(alice)
    )
    assert deleted.status_code == 200

    for invite in (expired, revoked):
        assert world.http.get(f"/invites/{invite['token']}").status_code == 410
        accept = world.http.post(
            f"/invites/{invite['token']}/accept", headers=world.as_user(bob)
        )
        assert accept.status_code == 410

    assert world.store.find_membership(
        workspace_id=world.store.find_workspace_by_slug(slug=slug)["id"], user_id=bob
    ) is None


def test_accepting_requires_a_login(world):
    alice = world.user("alice")
    invite = world.invite(alice, world.workspace(alice)["slug"])

    assert world.http.post(f"/invites/{invite['token']}/accept").status_code == 401


def test_one_link_lets_several_people_join(world):
    alice, bob, carol = world.user("alice"), world.user("bob"), world.user("carol")
    slug = world.workspace(alice)["slug"]
    token = world.invite(alice, slug)["token"]

    for person in (bob, carol):
        response = world.http.post(f"/invites/{token}/accept", headers=world.as_user(person))
        assert response.json() == {"slug": slug}

    members = world.http.get(f"/workspaces/{slug}/members", headers=world.as_user(alice)).json()
    assert {m["role"] for m in members["members"]} == {"owner", "member"}
    assert len(members["members"]) == 3


def test_accepting_twice_leaves_one_membership(world):
    alice, bob = world.user("alice"), world.user("bob")
    slug = world.workspace(alice)["slug"]
    token = world.invite(alice, slug)["token"]

    for _ in range(2):
        assert world.http.post(
            f"/invites/{token}/accept", headers=world.as_user(bob)
        ).status_code == 200

    members = world.http.get(f"/workspaces/{slug}/members", headers=world.as_user(alice)).json()
    assert len(members["members"]) == 2


def test_owner_accepting_own_link_stays_owner(world):
    alice = world.user("alice")
    workspace = world.workspace(alice)
    token = world.invite(alice, workspace["slug"])["token"]

    world.http.post(f"/invites/{token}/accept", headers=world.as_user(alice))

    assert world.store.find_membership(
        workspace_id=workspace["id"], user_id=alice
    )["role"] == "owner"


def test_an_invite_cannot_be_revoked_through_another_workspace(world):
    alice = world.user("alice")
    first = world.workspace(alice, "First")["slug"]
    second = world.workspace(alice, "Second")["slug"]
    invite = world.invite(alice, first)

    response = world.http.delete(
        f"/workspaces/{second}/invites/{invite['id']}", headers=world.as_user(alice)
    )

    assert response.status_code == 404
    assert world.http.get(f"/invites/{invite['token']}").status_code == 200


def test_a_member_cannot_remove_someone_else(world):
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]
    bob = _member(world, alice, slug, "bob")
    carol = _member(world, alice, slug, "carol")

    response = world.http.delete(
        f"/workspaces/{slug}/members/{carol}", headers=world.as_user(bob)
    )

    assert response.status_code == 403


def test_a_member_can_leave(world):
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]
    bob = _member(world, alice, slug)

    response = world.http.delete(f"/workspaces/{slug}/members/{bob}", headers=world.as_user(bob))

    assert response.status_code == 200
    assert world.http.get(f"/workspaces/{slug}", headers=world.as_user(bob)).status_code == 404


def test_the_owner_cannot_leave_or_be_removed(world):
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]

    response = world.http.delete(
        f"/workspaces/{slug}/members/{alice}", headers=world.as_user(alice)
    )

    assert response.status_code == 409


def test_removing_someone_who_is_not_a_member_is_404(world):
    alice, stranger = world.user("alice"), world.user("stranger")
    slug = world.workspace(alice)["slug"]

    response = world.http.delete(
        f"/workspaces/{slug}/members/{stranger}", headers=world.as_user(alice)
    )

    assert response.status_code == 404


def test_removed_members_next_request_is_404_with_the_same_token(world):
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]
    bob = _member(world, alice, slug)
    token_headers = world.as_user(bob)
    assert world.http.get(f"/workspaces/{slug}", headers=token_headers).status_code == 200

    world.http.delete(f"/workspaces/{slug}/members/{bob}", headers=world.as_user(alice))

    assert world.http.get(f"/workspaces/{slug}", headers=token_headers).status_code == 404


def test_a_removed_member_cannot_rejoin_through_a_link_that_already_existed(world):
    alice = world.user("alice")
    workspace = world.workspace(alice)
    slug = workspace["slug"]
    bob = world.user("bob")
    token = world.invite(alice, slug)["token"]
    world.http.post(f"/invites/{token}/accept", headers=world.as_user(bob))
    world.http.delete(f"/workspaces/{slug}/members/{bob}", headers=world.as_user(alice))

    response = world.http.post(f"/invites/{token}/accept", headers=world.as_user(bob))

    assert response.status_code == 410
    assert world.store.find_membership(workspace_id=workspace["id"], user_id=bob) is None


def test_the_owner_can_bring_a_removed_member_back_with_a_new_link(world):
    alice = world.user("alice")
    workspace = world.workspace(alice)
    slug = workspace["slug"]
    bob = _member(world, alice, slug)
    world.http.delete(f"/workspaces/{slug}/members/{bob}", headers=world.as_user(alice))

    fresh = world.invite(alice, slug)["token"]
    response = world.http.post(f"/invites/{fresh}/accept", headers=world.as_user(bob))

    assert response.status_code == 200
    assert world.store.find_membership(workspace_id=workspace["id"], user_id=bob) is not None


def test_someone_who_left_by_choice_can_come_back_through_the_same_link(world):
    alice = world.user("alice")
    workspace = world.workspace(alice)
    slug = workspace["slug"]
    bob = world.user("bob")
    token = world.invite(alice, slug)["token"]
    world.http.post(f"/invites/{token}/accept", headers=world.as_user(bob))
    world.http.delete(f"/workspaces/{slug}/members/{bob}", headers=world.as_user(bob))

    response = world.http.post(f"/invites/{token}/accept", headers=world.as_user(bob))

    assert response.status_code == 200


def test_removing_someone_ends_every_existing_link(world):
    # Otherwise they could rejoin from a new account. Nothing about a reusable link ties it to
    # a person, so the link itself has to go.
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]
    bob = _member(world, alice, slug)
    other_link = world.invite(alice, slug)["token"]

    response = world.http.delete(
        f"/workspaces/{slug}/members/{bob}", headers=world.as_user(alice)
    )

    assert response.json()["invites_revoked"] is True
    assert world.http.get(f"/invites/{other_link}").status_code == 410
    new_account = world.user("bobs-other-account")
    assert world.http.post(
        f"/invites/{other_link}/accept", headers=world.as_user(new_account)
    ).status_code == 410


def test_leaving_by_choice_does_not_end_anyones_links(world):
    alice = world.user("alice")
    slug = world.workspace(alice)["slug"]
    bob = _member(world, alice, slug)
    link = world.invite(alice, slug)["token"]

    response = world.http.delete(f"/workspaces/{slug}/members/{bob}", headers=world.as_user(bob))

    assert response.json()["invites_revoked"] is False
    assert world.http.get(f"/invites/{link}").status_code == 200


def test_accepting_while_being_removed_does_not_leave_the_person_in(world):
    alice = world.user("alice")
    workspace = world.workspace(alice)
    slug = workspace["slug"]
    bob = world.user("bob")
    token = world.invite(alice, slug)["token"]
    real_add = world.store.add_member

    def removal_lands_during_the_accept(**kwargs):
        # The accept already read the link as valid. The owner's removal lands now.
        world.store.revoke_all_invites(workspace_id=workspace["id"])
        real_add(**kwargs)

    world.store.add_member = removal_lands_during_the_accept

    response = world.http.post(f"/invites/{token}/accept", headers=world.as_user(bob))

    world.store.add_member = real_add
    assert response.status_code == 410
    assert world.store.find_membership(workspace_id=workspace["id"], user_id=bob) is None


def test_a_race_recheck_never_removes_someone_who_was_already_in(world):
    alice = world.user("alice")
    workspace = world.workspace(alice)
    token = world.invite(alice, workspace["slug"])["token"]
    real_find = world.store.find_invite_by_hash
    calls = []

    def revoked_after_first_read(**kwargs):
        row = real_find(**kwargs)
        calls.append(1)
        if len(calls) > 1:
            row = {**row, "revoked_at": "2026-01-01T00:00:00+00:00"}
        return row

    world.store.find_invite_by_hash = revoked_after_first_read

    world.http.post(f"/invites/{token}/accept", headers=world.as_user(alice))

    world.store.find_invite_by_hash = real_find
    assert world.store.find_membership(
        workspace_id=workspace["id"], user_id=alice
    )["role"] == "owner"


def test_deploy_entitlement_follows_the_flag():
    assert can_deploy({"deploy_enabled": True}) is True
    assert can_deploy({"deploy_enabled": False}) is False
