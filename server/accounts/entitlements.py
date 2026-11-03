def can_deploy(workspace):
    """Whether this workspace may deploy a model. The one place that decides it.

    Today it reads a flag set by hand in the database. The payment gateway replaces this
    function; nothing that calls it needs to change.
    """
    return bool(workspace.get("deploy_enabled"))
