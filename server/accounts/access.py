from fastapi import Depends, HTTPException

from accounts.deps import get_account_store, get_current_user, get_metadata_store


def _not_found():
    # The same answer for "doesn't exist" and "not yours". Anything else would let a stranger
    # confirm that a workspace or model exists by probing ids and slugs.
    return HTTPException(404, detail={"code": "not_found", "message": "Not found."})


class Access:
    """What the logged-in caller may reach. Every route authorizes through this.

    Membership is read fresh each time, so removing someone cuts them off on their very next
    request, however long their access token has left.
    """

    def __init__(self, *, user, accounts, metadata_store):
        self.user = user
        self._accounts = accounts
        self._metadata_store = metadata_store

    def _member_view(self, workspace):
        if workspace is None:
            raise _not_found()
        membership = self._accounts.find_membership(
            workspace_id=workspace["id"], user_id=self.user["id"]
        )
        if membership is None:
            raise _not_found()
        return {**workspace, "role": membership["role"]}

    def workspace(self, slug):
        return self._member_view(self._accounts.find_workspace_by_slug(slug=slug))

    def workspace_by_id(self, workspace_id):
        return self._member_view(self._accounts.find_workspace(workspace_id=workspace_id))

    def owned_workspace(self, slug):
        return self._require_owner(self.workspace(slug))

    def _require_owner(self, workspace):
        if workspace["role"] != "owner":
            raise HTTPException(
                403,
                detail={"code": "owner_only", "message": "Only the workspace owner can do this."},
            )
        return workspace

    def owned_workspace_by_id(self, workspace_id):
        return self._require_owner(self.workspace_by_id(workspace_id))

    def version(self, model_version_id):
        version = self._metadata_store.find_model_version(model_version_id=model_version_id)
        if version is None:
            raise _not_found()
        self.workspace_by_id(version["workspace_id"])
        return version

    def model(self, model_id):
        model = self._metadata_store.find_model_by_id(model_id=model_id)
        if model is None:
            raise _not_found()
        self.workspace_by_id(model["workspace_id"])
        return model


def get_access(
    user=Depends(get_current_user),
    accounts=Depends(get_account_store),
    metadata_store=Depends(get_metadata_store),
):
    return Access(user=user, accounts=accounts, metadata_store=metadata_store)
