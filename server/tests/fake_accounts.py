"""An in-memory stand-in for SupabaseAccountStore, so route tests exercise real auth logic."""

import uuid
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).isoformat()


class FakeAccountStore:
    def __init__(self):
        self.users = {}
        self.email_tokens = {}
        self.refresh_tokens = {}
        self.workspaces = {}
        self.members = {}
        self.invites = {}

    def create_user(self, *, email, full_name, password_hash):
        email = email.lower()
        if self.find_user_by_email(email=email):
            raise ValueError("duplicate key value violates unique constraint")
        row = {
            "id": f"usr_{uuid.uuid4().hex}",
            "email": email,
            "full_name": full_name,
            "password_hash": password_hash,
            "email_verified_at": None,
            "sessions_revoked_at": None,
            "created_at": _now(),
        }
        self.users[row["id"]] = row
        return dict(row)

    def find_user_by_email(self, *, email):
        for row in self.users.values():
            if row["email"] == email.lower():
                return dict(row)
        return None

    def find_user(self, *, user_id):
        row = self.users.get(user_id)
        return dict(row) if row else None

    def mark_email_verified(self, *, user_id, password_hash=None, full_name=None):
        row = self.users[user_id]
        row["email_verified_at"] = _now()
        if password_hash is not None:
            row["password_hash"] = password_hash
        if full_name is not None:
            row["full_name"] = full_name

    def reset_password(self, *, user_id, password_hash, last_reset, verify_email):
        user = self.users[user_id]
        if user["sessions_revoked_at"] != last_reset:
            return False
        user["password_hash"] = password_hash
        user["sessions_revoked_at"] = _now()
        if verify_email:
            user["email_verified_at"] = _now()
        for row in self.refresh_tokens.values():
            if row["user_id"] == user_id and row["revoked_at"] is None:
                row["revoked_at"] = _now()
        return True

    def save_email_token(
        self,
        *,
        user_id,
        purpose,
        token_hash,
        expires_at,
        pending_password_hash=None,
        pending_full_name=None,
    ):
        token_id = f"et_{uuid.uuid4().hex}"
        self.email_tokens[token_id] = {
            "id": token_id,
            "user_id": user_id,
            "purpose": purpose,
            "token_hash": token_hash,
            "expires_at": expires_at,
            "pending_password_hash": pending_password_hash,
            "pending_full_name": pending_full_name,
            "used_at": None,
            "created_at": _now(),
        }

    def find_email_token(self, *, token_hash, purpose):
        for row in self.email_tokens.values():
            if row["token_hash"] == token_hash and row["purpose"] == purpose:
                return dict(row)
        return None

    def consume_email_token(self, *, token_id):
        row = self.email_tokens[token_id]
        if row["used_at"] is not None:
            return False
        row["used_at"] = _now()
        return True

    def end_reset_links(self, *, user_id):
        for row in self.email_tokens.values():
            if (
                row["user_id"] == user_id
                and row["purpose"] == "reset"
                and row["used_at"] is None
            ):
                row["used_at"] = _now()

    def save_refresh_token(
        self, *, user_id, family_id, token_hash, expires_at, user_sessions_revoked_at
    ):
        token_id = f"rt_{uuid.uuid4().hex}"
        self.refresh_tokens[token_id] = {
            "id": token_id,
            "user_id": user_id,
            "family_id": family_id,
            "token_hash": token_hash,
            "expires_at": expires_at,
            "revoked_at": None,
            "user_sessions_revoked_at": user_sessions_revoked_at,
            "created_at": _now(),
        }

    def find_refresh_token(self, *, token_hash):
        for row in self.refresh_tokens.values():
            if row["token_hash"] == token_hash:
                return dict(row)
        return None

    def family_has_live_token(self, *, family_id):
        return any(
            row["family_id"] == family_id and row["revoked_at"] is None
            for row in self.refresh_tokens.values()
        )

    def revoke_refresh_token(self, *, token_id):
        row = self.refresh_tokens[token_id]
        if row["revoked_at"] is None:
            row["revoked_at"] = _now()

    def revoke_refresh_family(self, *, family_id):
        for row in self.refresh_tokens.values():
            if row["family_id"] == family_id and row["revoked_at"] is None:
                row["revoked_at"] = _now()

    def create_workspace(self, *, name, slug, owner_id):
        row = {
            "id": f"ws_{uuid.uuid4().hex}",
            "name": name,
            "slug": slug,
            "owner_id": owner_id,
            "deploy_enabled": False,
            "created_at": _now(),
        }
        self.workspaces[row["id"]] = row
        self.add_member(workspace_id=row["id"], user_id=owner_id, role="owner")
        return dict(row)

    def find_workspace_by_slug(self, *, slug):
        for row in self.workspaces.values():
            if row["slug"] == slug:
                return dict(row)
        return None

    def find_workspace(self, *, workspace_id):
        row = self.workspaces.get(workspace_id)
        return dict(row) if row else None

    def list_workspaces_for_user(self, *, user_id):
        return [
            {**self.workspaces[workspace_id], "role": row["role"]}
            for (workspace_id, member_id), row in self.members.items()
            if member_id == user_id
        ]

    def find_membership(self, *, workspace_id, user_id):
        row = self.members.get((workspace_id, user_id))
        return dict(row) if row else None

    def add_member(self, *, workspace_id, user_id, role):
        self.members.setdefault(
            (workspace_id, user_id),
            {"workspace_id": workspace_id, "user_id": user_id, "role": role, "joined_at": _now()},
        )

    def remove_member(self, *, workspace_id, user_id):
        self.members.pop((workspace_id, user_id), None)

    def list_members(self, *, workspace_id):
        return [
            {
                "user_id": member_id,
                "role": row["role"],
                "joined_at": row["joined_at"],
                "email": self.users[member_id]["email"],
                "full_name": self.users[member_id]["full_name"],
            }
            for (member_workspace, member_id), row in self.members.items()
            if member_workspace == workspace_id
        ]

    def create_invite(self, *, workspace_id, token_hash, created_by, expires_at):
        row = {
            "id": f"inv_{uuid.uuid4().hex}",
            "workspace_id": workspace_id,
            "token_hash": token_hash,
            "created_by": created_by,
            "expires_at": expires_at,
            "revoked_at": None,
            "created_at": _now(),
        }
        self.invites[row["id"]] = row
        return dict(row)

    def find_invite_by_hash(self, *, token_hash):
        for row in self.invites.values():
            if row["token_hash"] == token_hash:
                return dict(row)
        return None

    def list_invites(self, *, workspace_id):
        return [
            {key: value for key, value in row.items() if key != "token_hash"}
            for row in self.invites.values()
            if row["workspace_id"] == workspace_id
        ]

    def revoke_all_invites(self, *, workspace_id):
        for row in self.invites.values():
            if row["workspace_id"] == workspace_id and row["revoked_at"] is None:
                row["revoked_at"] = _now()

    def revoke_invite(self, *, invite_id, workspace_id):
        row = self.invites.get(invite_id)
        if row is None or row["workspace_id"] != workspace_id:
            return False
        row["revoked_at"] = _now()
        return True
