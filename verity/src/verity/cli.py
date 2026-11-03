import argparse
import getpass
import sys

import cloudpickle

from verity.auth import DEFAULT_ENDPOINT, LoginFailed, NotLoggedIn, login, logout
from verity.client import assemble


def _auth_command(argv, prompt, secret_prompt, login_fn, logout_fn):
    parser = argparse.ArgumentParser(prog=f"verity {argv[0]}")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    if argv[0] == "login":
        parser.add_argument("--email")
    args = parser.parse_args(argv[1:])

    if argv[0] == "logout":
        logout_fn(endpoint=args.endpoint)
        print(f"Logged out of {args.endpoint}.")
        return

    email = args.email or prompt("Email: ")
    try:
        user = login_fn(email=email, password=secret_prompt("Password: "), endpoint=args.endpoint)
    except LoginFailed as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
    print(f"Logged in to {args.endpoint} as {user['email']}.")


def main(
    argv=None,
    assemble_fn=assemble,
    prompt=input,
    secret_prompt=getpass.getpass,
    login_fn=login,
    logout_fn=logout,
):
    argv = sys.argv[1:] if argv is None else argv
    # Checked before the parser below, whose first positional is a model path.
    if argv and argv[0] in ("login", "logout"):
        _auth_command(argv, prompt, secret_prompt, login_fn, logout_fn)
        return

    parser = argparse.ArgumentParser(prog="verity")
    parser.add_argument("model_path", nargs="?", help="path to a cloudpickled model file")
    parser.add_argument("--demo", action="store_true", help="use a tiny built-in demo model instead of a file")
    parser.add_argument("--test-set", help="path to a cloudpickled (X_test, y_test) tuple to evaluate against")
    parser.add_argument("--workspace", required=True, help="slug of a workspace you belong to")
    parser.add_argument("--name", required=True, help="identifies this model across versions")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    args = parser.parse_args(argv)

    X_test = y_test = None

    if args.demo:
        from sklearn.linear_model import LogisticRegression

        X, y = [[0], [1], [2], [3]], [0, 0, 1, 1]
        model = LogisticRegression().fit(X, y)
        # The demo carries its own holdout so `--demo` walks the full loop —
        # identify, evaluate, gate — rather than stopping at identification.
        X_test, y_test = X, y
    elif args.model_path:
        with open(args.model_path, "rb") as f:
            model = cloudpickle.load(f)
    else:
        parser.error("either a model_path or --demo is required")

    if args.test_set:
        with open(args.test_set, "rb") as f:
            X_test, y_test = cloudpickle.load(f)

    try:
        result = assemble_fn(
            model,
            workspace=args.workspace,
            name=args.name,
            endpoint=args.endpoint,
            X_test=X_test,
            y_test=y_test,
        )
    except NotLoggedIn as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
    print(result)
    if result.get("status") == "production" and not result.get("deployment"):
        print("Promoted, but not deployed. The workspace owner deploys it from the website.")


if __name__ == "__main__":
    main()
