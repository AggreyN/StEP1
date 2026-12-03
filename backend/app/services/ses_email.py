"""Sending the weekly digest, and the signed link that unsubscribes from it.

The only module that talks to SES. SES_SENDER names the verified sender
identity; empty means nothing is sent. Mirrors services/notify.py's relation
to SNS: one client, short timeouts, a failure is logged and never raised.

The unsubscribe link needs to work with no sign-in — someone reading mail on
their phone, a week after the account that sent it was active. So it is not
a database row to look up, it is a value anyone can verify: HMAC-SHA256 over
the user id, keyed by DIGEST_UNSUBSCRIBE_SECRET. Forging one for a user you
are not requires the secret; there is nothing else to steal.
"""

from __future__ import annotations

import hashlib
import hmac
import logging

from app import config

log = logging.getLogger(__name__)


def _ses():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "ses",
        region_name=config.AWS_REGION,
        config=Config(connect_timeout=3, read_timeout=5, retries={"max_attempts": 2}),
    )


def send(*, to: str, subject: str, html: str, text: str) -> bool:
    """One HTML (with a plain-text fallback) email. True if SES took it.
    Never raises: a lost digest must not break the scheduler loop."""
    if not config.SES_SENDER:
        log.info("digest: SES_SENDER is empty; nothing sent")
        return False
    try:
        _ses().send_email(
            Source=config.SES_SENDER,
            Destination={"ToAddresses": [to]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Html": {"Data": html, "Charset": "UTF-8"},
                    "Text": {"Data": text, "Charset": "UTF-8"},
                },
            },
        )
    except Exception as exc:  # noqa: BLE001 - a lost email must not fail the run
        log.error("digest: SES send failed: %s", type(exc).__name__)
        return False
    return True


def _mac(user_id_str: str) -> str:
    return hmac.new(
        config.DIGEST_UNSUBSCRIBE_SECRET.encode(), user_id_str.encode(), hashlib.sha256
    ).hexdigest()


def unsubscribe_token(user_id: int) -> str:
    uid = str(user_id)
    return f"{uid}.{_mac(uid)}"


def verify_unsubscribe_token(token: str) -> int | None:
    """The user id the token names, or None if it does not check out."""
    uid, _, mac = token.partition(".")
    if not uid.isdigit() or not mac:
        return None
    if not hmac.compare_digest(mac, _mac(uid)):
        return None
    return int(uid)
