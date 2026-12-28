from accounts.store import SupabaseAccountStore
from fake_supabase import FakeSupabaseClient


def _store(rows=None):
    client = FakeSupabaseClient(rows=rows)
    return SupabaseAccountStore(client=client), client


def test_create_user_lowercases_email():
    store, client = _store()

    user = store.create_user(email="Alice@Example.COM", full_name="Alice", password_hash="h")

    table, payload = client.calls[0]
    assert table == "app_user"
    assert payload["email"] == "alice@example.com"
    assert payload["id"].startswith("usr_")
    assert user["email"] == "alice@example.com"


def test_find_user_by_email_is_case_insensitive():
    store, _ = _store(rows={"app_user": [{"id": "usr_1", "email": "alice@example.com"}]})

    assert store.find_user_by_email(email="ALICE@example.com")["id"] == "usr_1"


def test_consume_email_token_returns_true_the_first_time():
    store, client = _store(rows={"email_token": [{"id": "et_1", "used_at": None}]})

    assert store.consume_email_token(token_id="et_1") is True
    assert client.calls[0][3] == [("id", "et_1"), ("used_at", None)]


def test_consume_email_token_returns_false_when_already_used():
    store, _ = _store(rows={"email_token": [{"id": "et_1", "used_at": "2026-01-01"}]})

    assert store.consume_email_token(token_id="et_1") is False


def test_add_member_is_an_upsert_that_cannot_change_an_existing_role():
    store, client = _store()

    store.add_member(workspace_id="ws_1", user_id="usr_1", role="member")

    table, payload = client.calls[0]
    assert table == "workspace_member"
    assert payload == {"workspace_id": "ws_1", "user_id": "usr_1", "role": "member"}


def test_revoke_invite_is_scoped_to_its_workspace():
    store, _ = _store(
        rows={"workspace_invite": [{"id": "inv_1", "workspace_id": "ws_other", "revoked_at": None}]}
    )

    assert store.revoke_invite(invite_id="inv_1", workspace_id="ws_mine") is False
    assert store.revoke_invite(invite_id="inv_1", workspace_id="ws_other") is True


def test_list_workspaces_flattens_the_role_onto_each_workspace():
    store, _ = _store(
        rows={
            "workspace_member": [
                {"user_id": "usr_1", "role": "owner", "workspace": {"id": "ws_1", "name": "A"}}
            ]
        }
    )

    assert store.list_workspaces_for_user(user_id="usr_1") == [
        {"id": "ws_1", "name": "A", "role": "owner"}
    ]


def test_list_members_flattens_the_user_details():
    store, _ = _store(
        rows={
            "workspace_member": [
                {
                    "workspace_id": "ws_1",
                    "user_id": "usr_1",
                    "role": "owner",
                    "joined_at": "2026-01-01",
                    "app_user": {"email": "a@example.com", "full_name": "A"},
                }
            ]
        }
    )

    assert store.list_members(workspace_id="ws_1") == [
        {
            "user_id": "usr_1",
            "role": "owner",
            "joined_at": "2026-01-01",
            "email": "a@example.com",
            "full_name": "A",
        }
    ]


def test_invite_listing_never_selects_the_token_hash():
    store, client = _store(rows={"workspace_invite": []})

    store.list_invites(workspace_id="ws_1")

    assert "token_hash" not in client.calls[0][2]


def test_ending_reset_links_only_touches_that_users_unused_reset_links():
    store, client = _store()

    store.end_reset_links(user_id="usr_1")

    assert client.calls[0][0] == "email_token"
    assert client.calls[0][3] == [("user_id", "usr_1"), ("purpose", "reset"), ("used_at", None)]


def _reset(store, last_reset):
    return store.reset_password(
        user_id="usr_1", password_hash="new", last_reset=last_reset, verify_email=False
    )


def test_reset_password_changes_the_password_and_ends_sessions_in_one_write():
    store, client = _store(rows={"app_user": [{"id": "usr_1", "sessions_revoked_at": None}]})

    assert _reset(store, None) is True
    assert client.calls[0][0] == "app_user"
    assert client.calls[0][3] == [("id", "usr_1"), ("sessions_revoked_at", None)]
    assert client.calls[1][0] == "refresh_token"


def test_reset_password_does_nothing_if_another_reset_came_first():
    rows = {"app_user": [{"id": "usr_1", "sessions_revoked_at": "2026-01-02"}]}
    store, client = _store(rows=rows)

    assert _reset(store, "2026-01-01") is False
    assert len(client.calls) == 1


def test_a_refresh_token_is_stored_with_the_reset_it_was_issued_under():
    store, client = _store()

    store.save_refresh_token(
        user_id="usr_1",
        family_id="fam_1",
        token_hash="h",
        expires_at="2026-02-01",
        user_sessions_revoked_at="2026-01-01",
    )

    table, payload = client.calls[0]
    assert table == "refresh_token"
    assert payload["user_sessions_revoked_at"] == "2026-01-01"
