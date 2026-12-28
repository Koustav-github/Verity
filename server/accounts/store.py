import os
import uuid
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).isoformat()


class SupabaseAccountStore:
    """Users, workspaces and the tokens around them.

    Separate from SupabaseMetadataStore because these rows answer a different question:
    who someone is and what they may reach, rather than what happened to a model.
    """

    def __init__(self, client=None):
        if client is not None:
            self.client = client
        else:
            from supabase import create_client

            self.client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_KEY"])

    def create_user(self, *, email, full_name, password_hash):
        row = {
            "id": f"usr_{uuid.uuid4().hex}",
            "email": email.lower(),
            "full_name": full_name,
            "password_hash": password_hash,
        }
        self.client.table("app_user").insert(row).execute()
        return row

    def find_user_by_email(self, *, email):
        result = self.client.table("app_user").select("*").eq("email", email.lower()).execute()
        return result.data[0] if result.data else None

    def find_user(self, *, user_id):
        result = self.client.table("app_user").select("*").eq("id", user_id).execute()
        return result.data[0] if result.data else None

    def mark_email_verified(self, *, user_id, password_hash=None, full_name=None):
        changes = {"email_verified_at": _now()}
        if password_hash is not None:
            changes["password_hash"] = password_hash
        if full_name is not None:
            changes["full_name"] = full_name
        self.client.table("app_user").update(changes).eq("id", user_id).execute()

    def reset_password(self, *, user_id, password_hash, last_reset, verify_email):
        """Change the password and end every session. False if another reset got there first."""
        now = _now()
        changes = {"password_hash": password_hash, "sessions_revoked_at": now}
        if verify_email:
            changes["email_verified_at"] = now
        # One write, and only if no reset has happened since the caller looked. Of two racing,
        # the database lets a single one match.
        query = self.client.table("app_user").update(changes).eq("id", user_id)
        if last_reset is None:
            query = query.is_("sessions_revoked_at", "null")
        else:
            query = query.eq("sessions_revoked_at", last_reset)
        if not query.execute().data:
            return False
        # Already dead, since they no longer match the stamp. This keeps the rows honest.
        self.client.table("refresh_token").update({"revoked_at": now}).eq("user_id", user_id).is_(
            "revoked_at", "null"
        ).execute()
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
        self.client.table("email_token").insert(
            {
                "id": f"et_{uuid.uuid4().hex}",
                "user_id": user_id,
                "purpose": purpose,
                "token_hash": token_hash,
                "expires_at": expires_at,
                "pending_password_hash": pending_password_hash,
                "pending_full_name": pending_full_name,
            }
        ).execute()

    def find_email_token(self, *, token_hash, purpose):
        result = (
            self.client.table("email_token")
            .select("*")
            .eq("token_hash", token_hash)
            .eq("purpose", purpose)
            .execute()
        )
        return result.data[0] if result.data else None

    def consume_email_token(self, *, token_id):
        # The null filter is what makes this single-use under concurrency: of two clicks
        # racing on one link, only one update can match a row.
        result = (
            self.client.table("email_token")
            .update({"used_at": _now()})
            .eq("id", token_id)
            .is_("used_at", "null")
            .execute()
        )
        return bool(result.data)

    def end_reset_links(self, *, user_id):
        self.client.table("email_token").update({"used_at": _now()}).eq("user_id", user_id).eq(
            "purpose", "reset"
        ).is_("used_at", "null").execute()

    def save_refresh_token(
        self, *, user_id, family_id, token_hash, expires_at, user_sessions_revoked_at
    ):
        self.client.table("refresh_token").insert(
            {
                "id": f"rt_{uuid.uuid4().hex}",
                "user_id": user_id,
                "family_id": family_id,
                "token_hash": token_hash,
                "expires_at": expires_at,
                "user_sessions_revoked_at": user_sessions_revoked_at,
            }
        ).execute()

    def find_refresh_token(self, *, token_hash):
        result = (
            self.client.table("refresh_token").select("*").eq("token_hash", token_hash).execute()
        )
        return result.data[0] if result.data else None

    def family_has_live_token(self, *, family_id):
        result = (
            self.client.table("refresh_token")
            .select("id")
            .eq("family_id", family_id)
            .is_("revoked_at", "null")
            .limit(1)
            .execute()
        )
        return bool(result.data)

    def revoke_refresh_token(self, *, token_id):
        self.client.table("refresh_token").update({"revoked_at": _now()}).eq(
            "id", token_id
        ).is_("revoked_at", "null").execute()

    def revoke_refresh_family(self, *, family_id):
        self.client.table("refresh_token").update({"revoked_at": _now()}).eq(
            "family_id", family_id
        ).is_("revoked_at", "null").execute()

    def create_workspace(self, *, name, slug, owner_id):
        row = {
            "id": f"ws_{uuid.uuid4().hex}",
            "name": name,
            "slug": slug,
            "owner_id": owner_id,
            "deploy_enabled": False,
        }
        self.client.table("workspace").insert(row).execute()
        try:
            self.add_member(workspace_id=row["id"], user_id=owner_id, role="owner")
        except Exception:
            # Two writes with no transaction around them. A workspace with no owner row
            # can never be reached by anyone, so don't leave one behind.
            self.client.table("workspace").delete().eq("id", row["id"]).execute()
            raise
        return row

    def find_workspace_by_slug(self, *, slug):
        result = self.client.table("workspace").select("*").eq("slug", slug).execute()
        return result.data[0] if result.data else None

    def find_workspace(self, *, workspace_id):
        result = self.client.table("workspace").select("*").eq("id", workspace_id).execute()
        return result.data[0] if result.data else None

    def list_workspaces_for_user(self, *, user_id):
        result = (
            self.client.table("workspace_member")
            .select("role, workspace(*)")
            .eq("user_id", user_id)
            .execute()
        )
        return [{**row["workspace"], "role": row["role"]} for row in result.data or []]

    def find_membership(self, *, workspace_id, user_id):
        result = (
            self.client.table("workspace_member")
            .select("*")
            .eq("workspace_id", workspace_id)
            .eq("user_id", user_id)
            .execute()
        )
        return result.data[0] if result.data else None

    def add_member(self, *, workspace_id, user_id, role):
        # ignore_duplicates: accepting an invite twice, or an owner opening their own link,
        # must leave the existing row and its role exactly as they were.
        self.client.table("workspace_member").upsert(
            {"workspace_id": workspace_id, "user_id": user_id, "role": role},
            on_conflict="workspace_id,user_id",
            ignore_duplicates=True,
        ).execute()

    def remove_member(self, *, workspace_id, user_id):
        self.client.table("workspace_member").delete().eq("workspace_id", workspace_id).eq(
            "user_id", user_id
        ).execute()

    def list_members(self, *, workspace_id):
        result = (
            self.client.table("workspace_member")
            .select("user_id, role, joined_at, app_user(email, full_name)")
            .eq("workspace_id", workspace_id)
            .execute()
        )
        return [
            {
                "user_id": row["user_id"],
                "role": row["role"],
                "joined_at": row["joined_at"],
                "email": row["app_user"]["email"],
                "full_name": row["app_user"]["full_name"],
            }
            for row in result.data or []
        ]

    def create_invite(self, *, workspace_id, token_hash, created_by, expires_at):
        row = {
            "id": f"inv_{uuid.uuid4().hex}",
            "workspace_id": workspace_id,
            "token_hash": token_hash,
            "created_by": created_by,
            "expires_at": expires_at,
        }
        self.client.table("workspace_invite").insert(row).execute()
        return row

    def find_invite_by_hash(self, *, token_hash):
        result = (
            self.client.table("workspace_invite").select("*").eq("token_hash", token_hash).execute()
        )
        return result.data[0] if result.data else None

    def list_invites(self, *, workspace_id):
        result = (
            self.client.table("workspace_invite")
            .select("id, created_by, expires_at, revoked_at, created_at")
            .eq("workspace_id", workspace_id)
            .order("created_at", desc=True)
            .execute()
        )
        return result.data or []

    def revoke_all_invites(self, *, workspace_id):
        self.client.table("workspace_invite").update({"revoked_at": _now()}).eq(
            "workspace_id", workspace_id
        ).is_("revoked_at", "null").execute()

    def revoke_invite(self, *, invite_id, workspace_id):
        result = (
            self.client.table("workspace_invite")
            .update({"revoked_at": _now()})
            .eq("id", invite_id)
            .eq("workspace_id", workspace_id)
            .execute()
        )
        return bool(result.data)
