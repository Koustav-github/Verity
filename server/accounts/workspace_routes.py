import os
import re
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StringConstraints

from accounts import security
from accounts.access import get_access
from accounts.deps import get_account_store, get_current_user

router = APIRouter()

INVITE_DAYS = 7

WorkspaceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class CreateWorkspaceBody(BaseModel):
    name: WorkspaceName


def make_slug(name):
    """Built once and never changed, so links and API paths keep working if the name doesn't.
    The suffix is what keeps two workspaces called the same thing apart."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:40].strip("-")
    return f"{base or 'workspace'}-{secrets.token_hex(3)}"


def _invite_gone():
    return HTTPException(
        410,
        detail={
            "code": "invite_gone",
            "message": "This invite link has expired or been revoked. Ask for a new one.",
        },
    )


def _usable_invite(accounts, token):
    invite = accounts.find_invite_by_hash(token_hash=security.hash_token(token))
    if invite is None:
        raise HTTPException(
            404, detail={"code": "invite_not_found", "message": "This invite link isn't valid."}
        )
    expires_at = datetime.fromisoformat(invite["expires_at"])
    if invite.get("revoked_at") or expires_at <= datetime.now(timezone.utc):
        raise _invite_gone()
    return invite


@router.post("/workspaces", status_code=201)
def create_workspace(
    body: CreateWorkspaceBody,
    user=Depends(get_current_user),
    accounts=Depends(get_account_store),
):
    workspace = accounts.create_workspace(
        name=body.name, slug=make_slug(body.name), owner_id=user["id"]
    )
    return {**workspace, "role": "owner"}


@router.get("/workspaces")
def list_workspaces(user=Depends(get_current_user), accounts=Depends(get_account_store)):
    return {"workspaces": accounts.list_workspaces_for_user(user_id=user["id"])}


@router.get("/workspaces/{slug}")
def read_workspace(slug: str, access=Depends(get_access)):
    return access.workspace(slug)


@router.get("/workspaces/{slug}/members")
def list_members(slug: str, access=Depends(get_access), accounts=Depends(get_account_store)):
    workspace = access.workspace(slug)
    return {"members": accounts.list_members(workspace_id=workspace["id"])}


@router.delete("/workspaces/{slug}/members/{user_id}")
def remove_member(
    slug: str,
    user_id: str,
    access=Depends(get_access),
    accounts=Depends(get_account_store),
):
    workspace = access.workspace(slug)
    if workspace["role"] != "owner" and user_id != access.user["id"]:
        raise HTTPException(
            403, detail={"code": "owner_only", "message": "Only the owner can remove others."}
        )
    target = accounts.find_membership(workspace_id=workspace["id"], user_id=user_id)
    if target is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Not found."})
    if target["role"] == "owner":
        raise HTTPException(
            409,
            detail={"code": "owner_cannot_leave", "message": "The owner can't leave a workspace."},
        )
    # Links are reusable and tied to nobody, so a removed person could rejoin through one, from
    # another account if need be. Ended before the membership, so there's no gap in between. The
    # owner makes a new link for anyone still waiting. Leaving by choice costs nobody anything.
    removed_by_owner = user_id != access.user["id"]
    if removed_by_owner:
        accounts.revoke_all_invites(workspace_id=workspace["id"])
    accounts.remove_member(workspace_id=workspace["id"], user_id=user_id)
    return {"status": "removed", "invites_revoked": removed_by_owner}


@router.post("/workspaces/{slug}/invites", status_code=201)
def create_invite(slug: str, access=Depends(get_access), accounts=Depends(get_account_store)):
    workspace = access.owned_workspace(slug)
    raw, token_hash = security.new_opaque_token()
    expires_at = (datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)).isoformat()
    invite = accounts.create_invite(
        workspace_id=workspace["id"],
        token_hash=token_hash,
        created_by=access.user["id"],
        expires_at=expires_at,
    )
    base = os.environ.get("VERITY_WEB_URL", "http://localhost:3000").rstrip("/")
    # The only time the token exists in readable form. Just its hash is stored, so a lost
    # link is replaced rather than looked up.
    return {
        "id": invite["id"],
        "url": f"{base}/join/{raw}",
        "token": raw,
        "expires_at": expires_at,
    }


@router.get("/workspaces/{slug}/invites")
def list_invites(slug: str, access=Depends(get_access), accounts=Depends(get_account_store)):
    workspace = access.owned_workspace(slug)
    return {"invites": accounts.list_invites(workspace_id=workspace["id"])}


@router.delete("/workspaces/{slug}/invites/{invite_id}")
def revoke_invite(
    slug: str,
    invite_id: str,
    access=Depends(get_access),
    accounts=Depends(get_account_store),
):
    workspace = access.owned_workspace(slug)
    if not accounts.revoke_invite(invite_id=invite_id, workspace_id=workspace["id"]):
        raise HTTPException(404, detail={"code": "not_found", "message": "Not found."})
    return {"status": "revoked"}


@router.get("/invites/{token}")
def preview_invite(token: str, accounts=Depends(get_account_store)):
    invite = _usable_invite(accounts, token)
    workspace = accounts.find_workspace(workspace_id=invite["workspace_id"])
    inviter = accounts.find_user(user_id=invite["created_by"])
    return {"workspace_name": workspace["name"], "invited_by": inviter["full_name"]}


@router.post("/invites/{token}/accept")
def accept_invite(
    token: str,
    user=Depends(get_current_user),
    accounts=Depends(get_account_store),
):
    invite = _usable_invite(accounts, token)
    workspace_id = invite["workspace_id"]
    if accounts.find_membership(workspace_id=workspace_id, user_id=user["id"]) is None:
        accounts.add_member(workspace_id=workspace_id, user_id=user["id"], role="member")
        # These writes share no transaction, so a removal could have ended this link just after
        # it was read. Checked again now that this person's row exists.
        latest = accounts.find_invite_by_hash(token_hash=invite["token_hash"])
        if latest.get("revoked_at"):
            accounts.remove_member(workspace_id=workspace_id, user_id=user["id"])
            raise _invite_gone()
    workspace = accounts.find_workspace(workspace_id=invite["workspace_id"])
    return {"slug": workspace["slug"]}
