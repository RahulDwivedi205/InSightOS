"""Outgoing email: password reset, address verification and workspace invitations.

Backends:
  resend   sends through Resend's HTTP API (https://resend.com/docs/api-reference/emails/send-email).
  console  logs the message instead (development). Outside development it logs only the
           recipient and subject, never the body, because the body holds a sign-in link.

Sending runs after the response (FastAPI background task) and never raises: a failed email must
not turn into an error that tells a caller whether an address has an account.
"""

from __future__ import annotations

import html
import logging
from collections import deque
from dataclasses import dataclass

import httpx

from app.core.config import Settings

logger = logging.getLogger("insightos.email")

RESEND_URL = "https://api.resend.com/emails"
# Last messages the console backend "sent", for local development and tests.
OUTBOX: deque[EmailMessage] = deque(maxlen=50)


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    text: str
    html: str


def _layout(heading: str, intro: str, button: str, link: str, footer: str) -> str:
    h, i, b, f = (html.escape(x) for x in (heading, intro, button, footer))
    url = html.escape(link, quote=True)
    return (
        '<div style="font-family:Arial,Helvetica,sans-serif;max-width:520px;margin:0 auto;'
        'padding:32px 24px;color:#111">'
        f'<h1 style="font-size:24px;margin:0 0 16px">{h}</h1>'
        f'<p style="font-size:16px;line-height:1.5;margin:0 0 24px">{i}</p>'
        f'<p style="margin:0 0 24px"><a href="{url}" style="background:#111;color:#fff;'
        f'padding:12px 20px;text-decoration:none;font-weight:bold;display:inline-block">{b}</a></p>'
        f'<p style="font-size:14px;line-height:1.5;color:#555;margin:0 0 8px">{f}</p>'
        f'<p style="font-size:12px;color:#777;word-break:break-all;margin:0">{url}</p>'
        "</div>"
    )


def password_reset_message(to: str, link: str) -> EmailMessage:
    intro = "Someone asked to reset the password for your InsightOS account. The link works once, for 1 hour."
    footer = "If it wasn't you, ignore this email: your password stays the same."
    return EmailMessage(
        to=to,
        subject="Reset your InsightOS password",
        text=f"{intro}\n\nReset your password: {link}\n\n{footer}\n",
        html=_layout("Reset your password", intro, "Choose a new password", link, footer),
    )


def verification_message(to: str, link: str) -> EmailMessage:
    intro = "Confirm this is your email address so you can reset your password if you ever forget it."
    footer = "If you didn't create an InsightOS account, ignore this email."
    return EmailMessage(
        to=to,
        subject="Confirm your email for InsightOS",
        text=f"{intro}\n\nConfirm your email: {link}\n\n{footer}\n",
        html=_layout("Confirm your email", intro, "Confirm email", link, footer),
    )


def invitation_message(to: str, link: str, inviter: str, workspace: str, role: str) -> EmailMessage:
    intro = (
        f"{inviter} invited you to the InsightOS workspace \u201c{workspace}\u201d as {role}. "
        "Log in or sign up with this email address, then open the link. It works for 7 days."
    )
    footer = "If you weren't expecting this, ignore this email."
    return EmailMessage(
        to=to,
        subject=f"You're invited to {workspace} on InsightOS",
        text=f"{intro}\n\nAccept the invitation: {link}\n\n{footer}\n",
        html=_layout(f"Join {workspace}", intro, "Accept invitation", link, footer),
    )


def send_email(settings: Settings, message: EmailMessage) -> bool:
    """Send `message`; returns whether it was accepted. Never raises."""
    if settings.email_backend == "resend":
        if not settings.resend_api_key:
            logger.error("email_not_sent reason=missing_resend_api_key subject=%r", message.subject)
            return False
        try:
            res = httpx.post(
                RESEND_URL,
                headers={"Authorization": f"Bearer {settings.resend_api_key}"},
                json={
                    "from": settings.email_from,
                    "to": [message.to],
                    "subject": message.subject,
                    "html": message.html,
                    "text": message.text,
                },
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            logger.error("email_not_sent reason=%s subject=%r", type(exc).__name__, message.subject)
            return False
        if res.status_code >= 400:
            # Resend's error body names the problem (unverified domain, bad key); no secrets in it.
            logger.error("email_rejected status=%s body=%s", res.status_code, res.text[:300])
            return False
        logger.info("email_sent subject=%r", message.subject)
        return True

    OUTBOX.append(message)
    if settings.api_env == "development":
        logger.warning("email_console to=%s subject=%r\n%s", message.to, message.subject, message.text)
    else:
        logger.warning("email_console_suppressed subject=%r (set EMAIL_BACKEND=resend)", message.subject)
    return True
