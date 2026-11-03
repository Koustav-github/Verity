"""Sends email through AWS SES, the same account S3 lives in, so no new vendor.

Shared by Falcon's alerts and account emails. VERITY_EMAIL_BACKEND=console logs messages
instead, for local work and tests. It has to be set on purpose: a server that is simply
misconfigured raises here rather than telling people an email is on its way when it isn't.
"""

import logging
import os

logger = logging.getLogger("verity.email")


def send_email(*, to, subject, body, client=None):
    backend = os.environ.get("VERITY_EMAIL_BACKEND", "ses")
    if backend == "console":
        # WARNING because plain uvicorn configures no logging, and anything lower would vanish.
        logger.warning("Email to %s\nSubject: %s\n\n%s", to, subject, body)
        return
    if backend != "ses":
        raise ValueError(f"unknown VERITY_EMAIL_BACKEND {backend!r}; use 'ses' or 'console'")

    client = client or _real_client()
    client.send_email(
        Source=os.environ["SES_SENDER"],
        Destination={"ToAddresses": [to]},
        Message={
            "Subject": {"Data": subject},
            "Body": {"Text": {"Data": body}},
        },
    )


def _real_client():
    import boto3

    return boto3.client("ses", region_name=os.environ.get("SES_REGION", "us-east-1"))
