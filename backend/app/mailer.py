"""Sending through Resend's HTTPS API (Render's free tier blocks SMTP), and the
signed tokens behind the links in each email."""

from __future__ import annotations

import asyncio
import hashlib
import hmac

from . import config, db

_RESEND_URL = "https://api.resend.com/emails"
# Resend's bot filter rejects default library User-Agents (see notify.py).
_USER_AGENT = "pi-coach/1.0 (+https://trypicoach.com)"


class QuotaExceeded(Exception):
    """Resend's daily or monthly allowance is used up: stop the run."""


class SendFailed(Exception):
    pass


def can_send() -> bool:
    return bool(config.RESEND_API_KEY and config.EMAIL_LINK_SECRET)


def sign(user_id: str) -> str:
    """The token in a user's email links. It only reaches their email settings."""
    mac = hmac.new(config.EMAIL_LINK_SECRET.encode(), f"email:{user_id}".encode(), hashlib.sha256).hexdigest()
    return f"{user_id}.{mac[:32]}"


def verify(token: str) -> str | None:
    """The user id a token was signed for, or None."""
    user_id, _, mac = (token or "").rpartition(".")
    if not config.EMAIL_LINK_SECRET or not user_id or not mac:
        return None
    return user_id if hmac.compare_digest(sign(user_id).encode(), token.encode()) else None


async def send(to: str, message: dict) -> str:
    """Send one rendered email ({subject, html, text, unsubscribe}); returns Resend's id."""
    payload: dict = {
        "from": config.REMINDER_EMAIL_FROM,
        "to": [to],
        "subject": message["subject"],
        "html": message["html"],
        "text": message["text"],
        "headers": {
            "List-Unsubscribe": f"<{message['unsubscribe']}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    }
    if config.EMAIL_REPLY_TO:
        payload["reply_to"] = config.EMAIL_REPLY_TO
    headers = {"Authorization": f"Bearer {config.RESEND_API_KEY}", "User-Agent": _USER_AGENT}
    for attempt in range(3):
        try:
            async with db.conn() as client:
                resp = await client.post(_RESEND_URL, headers=headers, json=payload)
        except Exception as exc:
            raise SendFailed(type(exc).__name__) from exc
        if resp.status_code == 429:
            if "quota" in resp.text:
                raise QuotaExceeded(resp.text[:200])
            await asyncio.sleep(1.5 * (attempt + 1))  # the per-second rate limit
            continue
        if resp.status_code >= 300:
            raise SendFailed(f"HTTP {resp.status_code}: {resp.text[:200]}")
        return str(resp.json().get("id") or "")
    raise SendFailed("rate limited")
