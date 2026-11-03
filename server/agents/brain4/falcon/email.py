"""Best-effort alert delivery. Failure here must never be the reason an alert goes
unrecorded; see notify.py for how that's enforced.
"""

from email_delivery import send_email


def send_alert_email(*, to, subject, body, client=None):
    send_email(to=to, subject=subject, body=body, client=client)
