"""Outgoing mail through SMTP (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM)."""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

from ..config import frontend_url, is_production, smtp_host, smtp_port

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15


def send_verification_email(address: str, token: str) -> None:
    """Send the link that confirms an address. Runs after the response and never raises: the user can ask for
    another letter. The token is in the URL fragment, so it reaches neither server logs nor the Referer."""
    link = f"{frontend_url()}/verify-email#{token}"
    host = smtp_host()
    if not host:
        if is_production():
            log.error("SMTP_HOST is not set: the verification letter was not sent")
        else:
            log.warning("SMTP_HOST is not set (development only), verification link: %s", link)
        return

    user = os.getenv("SMTP_USER", "").strip()
    message = EmailMessage()
    message["Subject"] = "Подтвердите email — Онлайн-Церковь"
    message["From"] = os.getenv("SMTP_FROM", "").strip() or user or "noreply@localhost"
    message["To"] = address
    message.set_content(
        "Мир вам!\n\nЧтобы подтвердить email на сайте «Онлайн-Церковь», откройте ссылку (действует 24 часа):\n"
        f"{link}\n\nЕсли вы не регистрировались, просто удалите это письмо.\n"
    )
    tls = ssl.create_default_context()
    try:
        if smtp_port() == 465:
            server = smtplib.SMTP_SSL(host, 465, timeout=TIMEOUT_SECONDS, context=tls)
        else:
            server = smtplib.SMTP(host, smtp_port(), timeout=TIMEOUT_SECONDS)
        with server:
            if user:  # a password never travels without TLS; a local relay without a login may do without it
                if smtp_port() != 465:
                    server.starttls(context=tls)
                server.login(user, os.getenv("SMTP_PASSWORD", ""))
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:  # the text of the error may contain the address
        log.error("Verification letter was not sent: %s", type(exc).__name__)
