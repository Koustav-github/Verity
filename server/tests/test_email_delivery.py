import logging

import pytest

import email_delivery
from agents.brain4.falcon.email import send_alert_email


class FakeSes:
    def __init__(self):
        self.calls = []

    def send_email(self, **kwargs):
        self.calls.append(kwargs)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("VERITY_EMAIL_BACKEND", raising=False)
    monkeypatch.delenv("SES_SENDER", raising=False)


def test_console_backend_logs_and_does_not_touch_ses(monkeypatch, caplog):
    monkeypatch.setenv("VERITY_EMAIL_BACKEND", "console")
    ses = FakeSes()

    with caplog.at_level(logging.INFO, logger="verity.email"):
        email_delivery.send_email(to="a@example.com", subject="Hi", body="the link", client=ses)

    assert ses.calls == []
    assert "a@example.com" in caplog.text
    assert "the link" in caplog.text


def test_console_email_is_visible_without_any_logging_setup(monkeypatch, caplog):
    # Under plain uvicorn nothing configures logging, so anything below WARNING vanishes and a
    # local signup would be stuck waiting for a link nobody can see.
    monkeypatch.setenv("VERITY_EMAIL_BACKEND", "console")

    with caplog.at_level(logging.DEBUG, logger="verity.email"):
        email_delivery.send_email(to="a@example.com", subject="Hi", body="the link")

    assert caplog.records[-1].levelno >= logging.WARNING


def test_ses_is_the_default_and_uses_ses_sender(monkeypatch):
    monkeypatch.setenv("SES_SENDER", "Verity <from@example.com>")
    ses = FakeSes()

    email_delivery.send_email(to="a@example.com", subject="Hi", body="the link", client=ses)

    assert ses.calls[0]["Source"] == "Verity <from@example.com>"
    assert ses.calls[0]["Destination"] == {"ToAddresses": ["a@example.com"]}
    assert ses.calls[0]["Message"]["Body"]["Text"]["Data"] == "the link"


def test_ses_backend_without_sender_raises():
    with pytest.raises(KeyError):
        email_delivery.send_email(to="a@example.com", subject="Hi", body="x", client=FakeSes())


def test_an_unknown_backend_raises_rather_than_silently_not_sending(monkeypatch):
    monkeypatch.setenv("VERITY_EMAIL_BACKEND", "consol")

    with pytest.raises(ValueError, match="consol"):
        email_delivery.send_email(to="a@example.com", subject="Hi", body="x", client=FakeSes())


def test_alert_email_still_goes_through_send_email(monkeypatch):
    monkeypatch.setenv("SES_SENDER", "from@example.com")
    ses = FakeSes()

    send_alert_email(to="a@example.com", subject="Alert", body="drifted", client=ses)

    assert ses.calls[0]["Message"]["Subject"]["Data"] == "Alert"
