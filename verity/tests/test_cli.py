import pytest

from verity.cli import main


def test_demo_flag_trains_a_model_and_calls_assemble_with_it():
    calls = []

    def fake_assemble(model, workspace, name, endpoint, **kwargs):
        calls.append({"model": model, "workspace": workspace, "name": name, "endpoint": endpoint, **kwargs})
        return {"model_version_id": "mv_test", "status": "pending"}

    main(
        ["--demo", "--workspace", "cli-test-ws", "--name", "demo-model", "--endpoint", "http://example.test"],
        assemble_fn=fake_assemble,
    )

    assert len(calls) == 1
    assert calls[0]["workspace"] == "cli-test-ws"
    assert calls[0]["name"] == "demo-model"
    assert calls[0]["endpoint"] == "http://example.test"
    assert hasattr(calls[0]["model"], "predict")


def test_the_demo_ships_a_holdout_so_it_exercises_the_whole_loop():
    calls = []

    def fake_assemble(model, workspace, name, endpoint, **kwargs):
        calls.append(kwargs)
        return {"status": "staging"}

    main(["--demo", "--workspace", "cli-test-ws", "--name", "demo-model"], assemble_fn=fake_assemble)

    assert len(calls[0]["X_test"]) == len(calls[0]["y_test"])
    assert len(calls[0]["y_test"]) > 0


def test_model_path_loads_a_cloudpickled_file_and_calls_assemble_with_it(tmp_path):
    import cloudpickle

    model_path = tmp_path / "model.pkl"
    model_path.write_bytes(cloudpickle.dumps({"kind": "fake-model"}))

    calls = []

    def fake_assemble(model, workspace, name, endpoint, **kwargs):
        calls.append(model)
        return {"model_version_id": "mv_test", "status": "pending"}

    main(
        [str(model_path), "--workspace", "cli-test-ws", "--name", "my-model"],
        assemble_fn=fake_assemble,
    )

    assert calls == [{"kind": "fake-model"}]


def test_a_test_set_file_is_loaded_and_passed_as_the_holdout(tmp_path):
    import cloudpickle

    model_path = tmp_path / "model.pkl"
    model_path.write_bytes(cloudpickle.dumps({"kind": "fake-model"}))
    test_set_path = tmp_path / "holdout.pkl"
    test_set_path.write_bytes(cloudpickle.dumps(([[0.0], [1.0]], [0, 1])))

    calls = []

    def fake_assemble(model, workspace, name, endpoint, **kwargs):
        calls.append(kwargs)
        return {"status": "staging"}

    main(
        [str(model_path), "--workspace", "ws_1", "--name", "my-model", "--test-set", str(test_set_path)],
        assemble_fn=fake_assemble,
    )

    assert calls[0]["X_test"] == [[0.0], [1.0]]
    assert calls[0]["y_test"] == [0, 1]


def test_a_model_without_a_test_set_is_uploaded_with_no_holdout(tmp_path):
    import cloudpickle

    model_path = tmp_path / "model.pkl"
    model_path.write_bytes(cloudpickle.dumps({"kind": "fake-model"}))

    calls = []

    def fake_assemble(model, workspace, name, endpoint, **kwargs):
        calls.append(kwargs)
        return {"status": "pending"}

    main([str(model_path), "--workspace", "ws_1", "--name", "my-model"], assemble_fn=fake_assemble)

    assert calls[0]["X_test"] is None
    assert calls[0]["y_test"] is None


def test_name_is_required():
    import pytest

    with pytest.raises(SystemExit):
        main(["--demo", "--workspace", "cli-test-ws"], assemble_fn=lambda **_: {})


def test_user_id_flag_is_gone():
    with pytest.raises(SystemExit):
        main(["--demo", "--user-id", "someone", "--name", "m"], assemble_fn=lambda *a, **k: {})


def test_cli_still_accepts_a_positional_model_path_alongside_the_subcommands(tmp_path):
    import cloudpickle

    model_path = tmp_path / "login"
    model_path.write_bytes(cloudpickle.dumps({"kind": "fake-model"}))
    calls = []

    main(
        [str(model_path), "--workspace", "ws_1", "--name", "m"],
        assemble_fn=lambda model, **kwargs: calls.append(model) or {},
    )

    assert calls == [{"kind": "fake-model"}]


def test_cli_login_prompts_without_echoing_the_password(capsys):
    seen = {}

    def fake_login(*, email, password, endpoint):
        seen.update(email=email, password=password, endpoint=endpoint)
        return {"email": email}

    def secret_prompt(prompt):
        seen["secret_prompted"] = True
        return "correct horse"

    main(
        ["login", "--endpoint", "http://server.test"],
        prompt=lambda text: "a@example.com",
        secret_prompt=secret_prompt,
        login_fn=fake_login,
    )

    assert seen == {
        "email": "a@example.com",
        "password": "correct horse",
        "endpoint": "http://server.test",
        "secret_prompted": True,
    }
    output = capsys.readouterr().out
    assert "a@example.com" in output
    assert "correct horse" not in output


def test_cli_login_reports_a_failure_and_exits_nonzero(capsys):
    from verity.auth import LoginFailed

    def fake_login(**kwargs):
        raise LoginFailed("Wrong email or password.")

    with pytest.raises(SystemExit) as caught:
        main(
            ["login"],
            prompt=lambda text: "a@example.com",
            secret_prompt=lambda text: "nope",
            login_fn=fake_login,
        )

    assert caught.value.code == 1
    assert "Wrong email or password." in capsys.readouterr().err


def test_cli_logout_calls_logout(capsys):
    seen = {}

    main(["logout", "--endpoint", "http://server.test"], logout_fn=lambda **kw: seen.update(kw))

    assert seen == {"endpoint": "http://server.test"}


def test_upload_without_a_session_says_to_log_in_not_a_traceback(capsys):
    from verity.auth import NotLoggedIn

    def fake_assemble(*args, **kwargs):
        raise NotLoggedIn("Not logged in. Run `verity login` first.")

    with pytest.raises(SystemExit) as caught:
        main(["--demo", "--workspace", "ws_1", "--name", "m"], assemble_fn=fake_assemble)

    assert caught.value.code == 1
    assert "verity login" in capsys.readouterr().err


def test_a_promotion_says_clearly_that_nothing_was_deployed(capsys):
    main(
        ["--demo", "--workspace", "ws_1", "--name", "m"],
        assemble_fn=lambda *a, **k: {"status": "production", "deployment": None},
    )

    assert "not deployed" in capsys.readouterr().out.lower()
