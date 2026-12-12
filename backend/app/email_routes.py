"""Email endpoints: a user's preferences, the signed-out links inside emails, the
bounce webhook, the scheduled tick, and the owner's announcement composer."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from . import config, db, email_jobs, emails, mailer, reminders
from .auth import current_user, require_admin
from .ratelimit import rate_limit

log = logging.getLogger("uvicorn.error")
router = APIRouter()

Which = Literal["reminders", "features", "all"]
Audience = Literal["all", "away14", "noplan"]


class EmailPrefs(BaseModel):
    cadence: Literal["off", "weekly", "few", "daily"] = "few"
    send_window: Literal["morning", "afternoon", "evening"] = "afternoon"
    study: bool = True
    inactivity: bool = True
    recap: bool = True
    chapter: bool = True
    features: bool = False


class EmailPrefsOut(EmailPrefs):
    timezone: str = ""
    suppressed: bool = False


class Seen(BaseModel):
    timezone: str = Field(default="", max_length=64)


class Draft(BaseModel):
    subject: str = Field(min_length=1, max_length=150)
    body: str = Field(min_length=1, max_length=5000)


class TestSend(Draft):
    to: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s,<>]+@[^@\s,<>]+\.[^@\s,<>]+$")


class NewBroadcast(Draft):
    audience: Audience = "all"
    # The count the owner confirmed. A different one means the list moved.
    expected: int = Field(ge=1)


def _require_accounts() -> None:
    if not config.has_supabase():
        raise HTTPException(status_code=503, detail="Accounts are not enabled on this server.")


def _db_error(what: str, exc: Exception) -> HTTPException:
    log.warning("%s failed: %s", what, exc)
    return HTTPException(status_code=502, detail=f"Couldn't {what}.")


async def _prefs_out(user_id: str) -> EmailPrefsOut:
    p = reminders.prefs_of(await db.get_email_pref(user_id))
    return EmailPrefsOut(**{k: p[k] for k in EmailPrefs.model_fields}, timezone=p.get("timezone") or "",
                         suppressed=bool(p.get("suppressed_at")))


async def _load_prefs(user_id: str) -> EmailPrefsOut:
    try:
        return await _prefs_out(user_id)
    except httpx.HTTPError as exc:
        raise _db_error("load your email settings", exc) from exc


async def _save_prefs(user_id: str, req: EmailPrefs) -> EmailPrefsOut:
    try:
        await db.upsert_email_pref(user_id, {**req.model_dump(), "features_choice_at": "now()"})
        return await _prefs_out(user_id)
    except httpx.HTTPError as exc:
        raise _db_error("save your email settings", exc) from exc


# --- signed in ------------------------------------------------------------------


@router.get("/api/email/prefs", response_model=EmailPrefsOut)
async def get_prefs(user: dict = Depends(current_user)) -> EmailPrefsOut:
    _require_accounts()
    return await _load_prefs(user["id"])


@router.put("/api/email/prefs", response_model=EmailPrefsOut)
async def put_prefs(req: EmailPrefs, user: dict = Depends(current_user)) -> EmailPrefsOut:
    _require_accounts()
    return await _save_prefs(user["id"], req)


@router.post("/api/email/seen")
async def seen(req: Seen, user: dict = Depends(current_user)) -> dict:
    """A signed-in visit: remember when, and the browser's timezone for send times."""
    _require_accounts()
    fields: dict = {"last_visit_at": "now()"}
    if req.timezone and reminders.valid_timezone(req.timezone):
        fields["timezone"] = req.timezone
    try:
        await db.upsert_email_pref(user["id"], fields)
    except httpx.HTTPError as exc:
        raise _db_error("record that", exc) from exc
    return {"ok": True}


# --- links inside emails (signed out) ------------------------------------------


def _token_user(t: str = Query(default="", max_length=200)) -> str:
    _require_accounts()
    user_id = mailer.verify(t)
    if not user_id:
        raise HTTPException(status_code=403, detail="That link isn't valid. Sign in to change your email settings.")
    return user_id


@router.get("/api/email/link", response_model=EmailPrefsOut, dependencies=[Depends(rate_limit)])
async def link_prefs(user_id: str = Depends(_token_user)) -> EmailPrefsOut:
    return await _load_prefs(user_id)


@router.put("/api/email/link", response_model=EmailPrefsOut, dependencies=[Depends(rate_limit)])
async def link_save(req: EmailPrefs, user_id: str = Depends(_token_user)) -> EmailPrefsOut:
    return await _save_prefs(user_id, req)


@router.get("/api/email/unsubscribe", include_in_schema=False)
def unsubscribe_page(t: str = Query(default="", max_length=200),
                     which: Which = Query(default="reminders", alias="list")) -> RedirectResponse:
    """A GET changes nothing: mail scanners follow every link. Show the page."""
    token = t if mailer.verify(t) else ""
    return RedirectResponse(emails.preferences_url(token, which), status_code=303)


@router.post("/api/email/unsubscribe", dependencies=[Depends(rate_limit)])
async def unsubscribe(which: Which = Query(default="reminders", alias="list"),
                      user_id: str = Depends(_token_user)) -> dict:
    """One-click unsubscribe (the List-Unsubscribe-Post header and our page's button)."""
    fields: dict = {}
    if which in ("reminders", "all"):
        fields["cadence"] = "off"
    if which in ("features", "all"):
        fields.update(features=False, features_choice_at="now()")
    try:
        await db.upsert_email_pref(user_id, fields)
    except httpx.HTTPError as exc:
        raise _db_error("unsubscribe you", exc) from exc
    return {"ok": True}


# --- bounces and complaints ------------------------------------------------------


def valid_signature(secret: str, msg_id: str, timestamp: str, body: bytes, header: str, now: float) -> bool:
    """Resend signs webhooks the Svix way: HMAC-SHA256 of "id.timestamp.body"."""
    try:
        key = base64.b64decode(secret.removeprefix("whsec_"))
        if abs(now - int(timestamp)) > 300:
            return False
    except ValueError:
        return False
    expected = base64.b64encode(hmac.new(key, f"{msg_id}.{timestamp}.".encode() + body, hashlib.sha256).digest())
    return any(hmac.compare_digest(expected, part.partition(",")[2].encode()) for part in header.split())


@router.post("/api/webhooks/resend", include_in_schema=False)
async def resend_webhook(request: Request, svix_id: str = Header(default=""), svix_timestamp: str = Header(default=""),
                         svix_signature: str = Header(default="")) -> dict:
    if not config.RESEND_WEBHOOK_SECRET:
        raise HTTPException(status_code=404, detail="Not found.")
    body = await request.body()
    if not valid_signature(config.RESEND_WEBHOOK_SECRET, svix_id, svix_timestamp, body, svix_signature, time.time()):
        raise HTTPException(status_code=403, detail="Bad signature.")
    try:
        event = json.loads(body)
        kind, data = event.get("type"), event.get("data") or {}
    except (ValueError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail="Bad payload.") from exc
    hard = kind == "email.bounced" and str((data.get("bounce") or {}).get("type", "Permanent")).lower() == "permanent"
    if not (hard or kind == "email.complained") or not data.get("email_id"):
        return {"ok": True}
    try:
        row = await db.email_log_by_provider(str(data["email_id"]))
        if row:
            await db.upsert_email_pref(str(row["user_id"]), {
                "suppressed_at": "now()", "suppress_reason": "bounce" if hard else "complaint"})
    except httpx.HTTPError as exc:
        raise _db_error("record that", exc) from exc  # Resend retries
    return {"ok": True}


# --- the scheduled run ------------------------------------------------------------


@router.post("/api/jobs/email-tick", include_in_schema=False)
async def email_tick(x_job_secret: str = Header(default="")) -> dict:
    if not config.JOB_SECRET:
        raise HTTPException(status_code=404, detail="Not found.")
    if not hmac.compare_digest(x_job_secret.encode(), config.JOB_SECRET.encode()):
        raise HTTPException(status_code=403, detail="Wrong secret.")
    _require_accounts()
    try:
        return await email_jobs.run()
    except httpx.HTTPError as exc:
        raise _db_error("run the email job", exc) from exc


# --- owner: status and announcements ------------------------------------------------

_ADMIN = [Depends(rate_limit), Depends(require_admin)]


@router.get("/api/admin/email/status", dependencies=_ADMIN)
async def admin_status() -> dict:
    """Mode, quota used, and what the rules would send over the next day."""
    _require_accounts()
    now = datetime.now(timezone.utc)
    try:
        today, month = await email_jobs.sent_counts(now)
        ahead = await email_jobs.forecast(await email_jobs.load_accounts(), now)
        history = await db.list_broadcasts(limit=20)
        for b in history:
            rows = await db.broadcast_log(b["id"])
            b["sent"] = sum(1 for r in rows if r["status"] == "sent")
            b["failed"] = sum(1 for r in rows if r["status"] == "failed")
    except httpx.HTTPError as exc:
        raise _db_error("load email status (has the new SQL been run?)", exc) from exc
    return {
        "mode": config.EMAIL_MODE, "can_send": mailer.can_send(), "sent_today": today, "sent_month": month,
        "daily_cap": config.EMAIL_DAILY_CAP, "monthly_cap": config.EMAIL_MONTHLY_CAP,
        "forecast": ahead, "broadcasts": history,
    }


@router.get("/api/admin/email/results", dependencies=_ADMIN)
async def admin_results() -> dict:
    """Emails sent by type over the last 30 days, and how many people came back within 3 days."""
    _require_accounts()
    try:
        return await email_jobs.results(datetime.now(timezone.utc))
    except httpx.HTTPError as exc:
        raise _db_error("load email results", exc) from exc


@router.get("/api/admin/email/audience", dependencies=_ADMIN)
async def admin_audience(audience: Audience = "all") -> dict:
    _require_accounts()
    try:
        people = await email_jobs.broadcast_audience(await email_jobs.load_accounts(), audience,
                                                     datetime.now(timezone.utc))
    except httpx.HTTPError as exc:
        raise _db_error("count that audience", exc) from exc
    return {"count": len(people)}


@router.post("/api/admin/email/preview", dependencies=_ADMIN)
def admin_preview(req: Draft) -> dict:
    message = emails.render_broadcast(req.subject, req.body, "preview")
    return {"subject": message["subject"], "text": message["text"]}


@router.post("/api/admin/email/test", dependencies=_ADMIN)
async def admin_test(req: TestSend) -> dict:
    """Send the draft to one address the owner typed, whatever EMAIL_MODE is."""
    if not mailer.can_send():
        raise HTTPException(status_code=503, detail="Set RESEND_API_KEY and EMAIL_LINK_SECRET first.")
    message = emails.render_broadcast(f"[Test] {req.subject}", req.body, "test")
    try:
        await mailer.send(req.to, message)
    except (mailer.SendFailed, mailer.QuotaExceeded) as exc:
        raise HTTPException(status_code=502, detail=f"Resend refused it: {exc}") from exc
    return {"ok": True}


@router.post("/api/admin/email/broadcasts", dependencies=_ADMIN)
async def admin_create(req: NewBroadcast) -> dict:
    """Queue an announcement. The next live ticks send it."""
    _require_accounts()
    try:
        people = await email_jobs.broadcast_audience(await email_jobs.load_accounts(), req.audience,
                                                     datetime.now(timezone.utc))
        if len(people) != req.expected:
            raise HTTPException(status_code=409, detail=f"The audience is now {len(people)}. Check it and confirm again.")
        row = await db.insert_broadcast({"subject": req.subject.strip(), "body": req.body.strip(),
                                         "audience": req.audience})
    except httpx.HTTPError as exc:
        raise _db_error("queue that", exc) from exc
    return {"id": row["id"], "count": len(people)}


@router.post("/api/admin/email/broadcasts/{broadcast_id}/cancel", dependencies=_ADMIN)
async def admin_cancel(broadcast_id: str) -> dict:
    _require_accounts()
    try:
        rows = await db.update_broadcast(broadcast_id, {"status": "cancelled"}, only_status="queued")
    except httpx.HTTPError as exc:
        raise _db_error("cancel that", exc) from exc
    if not rows:
        raise HTTPException(status_code=404, detail="That announcement isn't queued.")
    return {"ok": True}
