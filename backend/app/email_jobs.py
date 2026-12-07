"""The hourly email run: load, decide (reminders.py), render (emails.py), send.

Reads only, apart from the send log and `intro_sent_at`. In particular it never
writes `study_plan`: today's list is recomputed with plan.day_snapshot and
thrown away, so an email can't freeze a day or score one into history.
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from . import chapters, config, db, diagnostic, emails, mailer, plan, progress, reminders

log = logging.getLogger("uvicorn.error")

# Resend allows a couple of requests a second.
SEND_INTERVAL = 0.6
_lock = asyncio.Lock()

_TABLES = ("sessions", "activity", "progress", "diagnostics", "plans", "logs", "names",
           "members", "chapters", "posts", "messages", "reads")


def launch_date() -> date | None:
    try:
        return date.fromisoformat(config.EMAIL_LAUNCH_DATE) if config.EMAIL_LAUNCH_DATE else None
    except ValueError:
        log.warning("EMAIL_LAUNCH_DATE is not YYYY-MM-DD: every account will get the intro first")
        return None


# --- loading ------------------------------------------------------------------


async def load_accounts() -> list[tuple[dict, dict]]:
    """Every account with its complete preferences."""
    users = [u for u in await db.list_email_recipients() if u.get("id")]
    rows = await db.rows_for_users("email_pref", [u["id"] for u in users], db.PREF_SELECT, order="user_id.asc")
    by_id = {str(r["user_id"]): r for r in rows}
    return [(u, reminders.prefs_of(by_id.get(str(u["id"])))) for u in users]


def _group(rows: list[dict], key: str = "user_id") -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        out[str(r.get(key))].append(r)
    return out


async def load_data(ids: list[str]) -> dict:
    """Everything the rules read, for these users, in a handful of batch queries."""
    if not ids:
        return {k: {} for k in _TABLES}
    sessions, activity, terms_rows, diags, plans, logs, members, names = await asyncio.gather(
        db.rows_for_users("sessions", ids, "user_id," + db.PROGRESS_SELECT, order="created_at.desc"),
        db.rows_for_users("activity_event", ids, db.ACTIVITY_SELECT, order="created_at.desc"),
        db.rows_for_users("study_progress", ids, "user_id,term_id,status,correct_count,last_seen_at",
                          order="user_id.asc,term_id.asc"),
        db.rows_for_users("diagnostic_result", ids, "user_id,domains,created_at", order="created_at.desc"),
        db.rows_for_users("study_plan", ids, "user_id,event_id,stages,day_minutes,goal,today_date,today_tasks,history",
                          order="user_id.asc"),
        db.rows_for_users("email_log", ids, db.LOG_SELECT, order="created_at.desc"),
        db.rows_for_users("chapter_member", ids, db.MEMBER_SELECT, order="user_id.asc,chapter_id.asc",
                          extra={"role": "eq.student", "status": "eq.active"}),
        db.rows_for_users("profile", ids, "user_id,first_name", order="user_id.asc"),
    )
    chapter_ids = sorted({str(m["chapter_id"]) for m in members})
    student_ids = sorted({str(m["user_id"]) for m in members})
    chs = {str(c["id"]): c for c in await db.list_chapters(chapter_ids) if c.get("status") == "active"}
    posts, messages, reads = [], [], []
    if chs:
        since = (datetime.now(timezone.utc) - timedelta(days=120)).strftime("%Y-%m-%dT%H:%M:%SZ")
        posts, messages, reads = await asyncio.gather(
            db.rows_for_users("chapter_post", list(chs), db.POST_SELECT, column="chapter_id", order="created_at.desc",
                              extra={"created_at": f"gte.{since}"}),
            db.rows_for_users("chapter_message", student_ids, db.MESSAGE_SELECT, column="student_id",
                              order="created_at.desc", extra={"created_at": f"gte.{since}"}),
            db.rows_for_users("chapter_read", student_ids, "user_id,chapter_id,scope,seen_at",
                              order="user_id.asc,chapter_id.asc,scope.asc"),
        )
    return {
        "sessions": _group(sessions), "activity": _group(activity), "progress": _group(terms_rows),
        "diagnostics": _group(diags), "plans": {str(r["user_id"]): r for r in plans}, "logs": _group(logs),
        "names": {str(r["user_id"]): r.get("first_name") or "" for r in names},
        "members": _group(members), "chapters": chs, "posts": _group(posts, "chapter_id"),
        "messages": _group(messages, "student_id"), "reads": _group(reads),
    }


# --- one user's snapshot ------------------------------------------------------


def last_active(user: dict, prefs: dict, data: dict) -> datetime | None:
    uid = str(user["id"])
    return reminders.newest([
        user.get("last_sign_in_at"), prefs.get("last_visit_at"),
        *(r.get("created_at") for r in data["sessions"].get(uid, [])),
        *(r.get("created_at") for r in data["activity"].get(uid, [])),
        *(r.get("created_at") for r in data["diagnostics"].get(uid, [])),
        *(r.get("last_seen_at") for r in data["progress"].get(uid, [])),
    ])


def _plan_view(row: dict | None, diags: list[dict], prog: dict, weak: list[dict], sessions: list[date],
               live: list[date], day: date) -> dict | None:
    if not row:
        return None
    inputs = {k: row[k] for k in ("event_id", "stages", "day_minutes", "goal")}
    inputs["diagnostic"] = diagnostic.domain_rank(diags[0].get("domains") or []) if diags else {}
    built, _unsaved = plan.day_snapshot(row, inputs, prog, weak, day, sessions, live)
    if not built:
        return None
    today = plan.overlay_status(built["today"]["tasks"], prog, sessions, day, live)
    ahead = next((s for s in built["stages"] if not s["past"]), None)
    missed = False
    yesterday = day - timedelta(days=1)
    if row.get("today_date") == yesterday.isoformat():
        stored, _carry = plan.unpack_day(row.get("today_tasks"))
        missed = any(not t["done"] for t in plan.overlay_status(stored, prog, sessions, yesterday, live))
    return {
        "tasks": [{"title": t["title"], "minutes": t["minutes"], "kind": t["kind"]} for t in today if not t["done"]],
        "stage": ahead["name"] if ahead else "",
        "days_left": ahead["days_left"] if ahead else None,
        "missed_yesterday": missed,
    }


def _chapter_view(uid: str, data: dict, now: datetime) -> dict | None:
    posts, messages = [], []
    sessions, activity = data["sessions"].get(uid, []), data["activity"].get(uid, [])
    reads = {(str(r["chapter_id"]), r["scope"]): r.get("seen_at") for r in data["reads"].get(uid, [])}
    for m in data["members"].get(uid, []):
        cid = str(m["chapter_id"])
        ch = data["chapters"].get(cid)
        if not ch:
            continue
        seen_feed = reminders.parse_ts(reads.get((cid, "feed")))
        joined = reminders.parse_ts(m.get("approved_at"))
        for p in data["posts"].get(cid, []):
            if not chapters.visible_to(p, uid, "student") or str(p.get("author_id")) == uid:
                continue
            created = reminders.parse_ts(p.get("created_at"))
            due = reminders.parse_ts(p.get("due_at"))
            # Work already past due when they joined isn't theirs to chase.
            if joined and due and due < joined:
                continue
            done = (p.get("kind") == "assignment"
                    and chapters.assignment_status(p, sessions, activity, now)["status"] == "done")
            posts.append({**p, "done": done, "chapter_name": ch.get("name", ""),
                          "unread": bool(created and (seen_feed is None or created > seen_feed))})
        seen_thread = reminders.parse_ts(reads.get((cid, f"thread:{uid}")))
        for msg in data["messages"].get(uid, []):
            sent = reminders.parse_ts(msg.get("created_at"))
            if (str(msg.get("chapter_id")) == cid and str(msg.get("sender_id")) != uid and sent
                    and (seen_thread is None or sent > seen_thread)):
                messages.append(msg["created_at"])
    return {"posts": posts, "messages": messages} if posts or messages else None


def snapshot(user: dict, prefs: dict, data: dict, now: datetime) -> dict:
    uid = str(user["id"])
    here = reminders.local_now(prefs, now)
    today = here.date()
    # The planner's convention: JavaScript's getTimezoneOffset (minutes behind UTC).
    offset = -int(here.utcoffset().total_seconds() // 60)
    sessions = data["sessions"].get(uid, [])
    activity = data["activity"].get(uid, [])
    prog = plan.progress_map(data["progress"].get(uid, []), offset)
    weak = plan.weak_criteria(progress.compute_progress(sessions)["criterion_mastery"])
    diags = data["diagnostics"].get(uid, [])
    row = data["plans"].get(uid)
    view = _plan_view(row, diags, prog, weak, plan.session_dates(sessions, offset),
                      plan.live_dates(activity, offset), today)
    due = sum(1 for st in prog.values()
              if st["status"] == "known" and st["last_seen"]
              and (today - st["last_seen"]).days >= plan.review_interval(st["correct_count"]))
    week = now - timedelta(days=7)

    def recent(rows: list[dict], kind: str | None = None) -> list[dict]:
        return [r for r in rows if (kind is None or r.get("kind") == kind)
                and (reminders.parse_ts(r.get("created_at")) or week) > week]

    used = {r.get("kind") for r in activity}
    untried = [name for name, tried in (
        ("plan", row), ("diagnostic", diags), ("blitz", "blitz" in used), ("quiz", "quiz" in used),
        ("roleplay", sessions)) if not tried]
    return {
        "user": user, "prefs": prefs, "last_active": last_active(user, prefs, data),
        "logs": data["logs"].get(uid, []), "plan": view, "reviews_due": due, "untried": untried,
        "recap": {
            "roleplays": len(recent(sessions)), "quizzes": len(recent(activity, "quiz")),
            "blitzes": len(recent(activity, "blitz")),
            "flashcards": sum(int(r.get("score") or 0) for r in recent(activity, "flashcards")),
            "weak": [w["name"] for w in weak[:3]],
        },
        "chapter": _chapter_view(uid, data, now),
    }


def _decide_for(user: dict, prefs: dict, data: dict, now: datetime) -> dict | None:
    try:
        decision = reminders.decide(snapshot(user, prefs, data, now), now, launch_date())
    except Exception:  # one odd row must not stop everyone else's mail
        log.exception("reminder rules failed for user %s", user.get("id"))
        return None
    if decision:
        decision["user"] = user
        decision["first_name"] = data["names"].get(str(user["id"]), "")
    return decision


async def plan_reminders(accounts: list[tuple[dict, dict]], now: datetime) -> list[dict]:
    due = [(u, p) for u, p in accounts if u.get("confirmed") and reminders.due_for_a_look(p, now)]
    data = await load_data([str(u["id"]) for u, _ in due])
    return [d for d in (_decide_for(u, p, data, now) for u, p in due) if d]


async def forecast(accounts: list[tuple[dict, dict]], now: datetime) -> dict:
    """What each user would get at their next send window, ignoring the quota:
    the volume check to run before going live. Sends and writes nothing."""
    people = [(u, p) for u, p in accounts if u.get("confirmed")]
    data = await load_data([str(u["id"]) for u, _ in people])
    kinds: Counter = Counter()
    for user, prefs in people:
        here = reminders.local_now(prefs, now)
        start = reminders.WINDOWS.get(prefs["send_window"], reminders.WINDOWS["afternoon"])[0]
        at = here.replace(hour=start, minute=30, second=0, microsecond=0)
        if at < here:
            at += timedelta(days=1)
        decision = _decide_for(user, prefs, data, at.astimezone(timezone.utc))
        if decision:
            kinds[decision["kind"]] += 1
    return {
        "accounts": len(people),
        "next_day": dict(kinds),
        "total": sum(kinds.values()),
        "subscribers": sum(1 for _, p in people if p["features"] and not p.get("suppressed_at")),
    }


# --- results ------------------------------------------------------------------

RETURN_WITHIN = timedelta(days=3)


async def results(now: datetime, days: int = 30) -> dict:
    """What the emails achieved over the last `days`: how many went out, and how many of
    the people who got one did something in the app within 3 days of it. Only emails
    old enough to have had those 3 days are counted for the return figure."""
    since = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    log = await db.email_log_since(since)
    ids = sorted({str(r["user_id"]) for r in log})
    active: dict[str, list[datetime]] = {}
    if ids:
        extra = {"created_at": f"gte.{since}"}
        sessions, events, diags, terms = await asyncio.gather(
            db.rows_for_users("sessions", ids, "user_id,created_at", extra=extra),
            db.rows_for_users("activity_event", ids, "user_id,created_at", extra=extra),
            db.rows_for_users("diagnostic_result", ids, "user_id,created_at", extra=extra),
            db.rows_for_users("study_progress", ids, "user_id,last_seen_at", extra={"last_seen_at": f"gte.{since}"}),
        )
        for row in (*sessions, *events, *diags, *terms):
            t = reminders.parse_ts(row.get("created_at") or row.get("last_seen_at"))
            if t:
                active.setdefault(str(row["user_id"]), []).append(t)
    kinds: dict[str, Counter] = {}
    for r in log:
        sent_at = reminders.parse_ts(r["created_at"])
        k = kinds.setdefault(r["kind"], Counter())
        if r["status"] == "failed":
            k["failed"] += 1
        if r["status"] != "sent" or not sent_at:
            continue
        k["sent"] += 1
        if sent_at + RETURN_WITHIN <= now:
            k["matured"] += 1
            if any(sent_at < t <= sent_at + RETURN_WITHIN for t in active.get(str(r["user_id"]), [])):
                k["returned"] += 1
    rows = [{"kind": kind, "sent": c["sent"], "failed": c["failed"], "matured": c["matured"],
             "returned": c["returned"]} for kind, c in kinds.items()]
    return {"days": days, "kinds": sorted(rows, key=lambda r: -r["sent"])}


# --- sending ------------------------------------------------------------------


async def sent_counts(now: datetime) -> tuple[int, int]:
    day = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    today, month = await asyncio.gather(
        db.count_email_since(day.strftime("%Y-%m-%dT%H:%M:%SZ")),
        db.count_email_since(day.replace(day=1).strftime("%Y-%m-%dT%H:%M:%SZ")),
    )
    return today, month


async def _deliver(user: dict, row: dict, message: dict) -> str:
    """Claim, send, record. Returns sent | skipped | failed."""
    log_id = await db.claim_email(row)
    if not log_id:
        return "skipped"
    try:
        provider_id = await mailer.send(user["email"], message)
    except mailer.QuotaExceeded:
        await db.delete_email_log(log_id)
        raise
    except mailer.SendFailed as exc:
        # Keep the row: retrying all day against a bad address helps nobody.
        log.warning("email send failed: %s", exc)
        await db.update_email_log(log_id, {"status": "failed"})
        return "failed"
    await db.update_email_log(log_id, {"status": "sent", "provider_id": provider_id})
    return "sent"


async def _send_reminders(chosen: list[dict], now: datetime, result: Counter) -> None:
    for d in chosen:
        user = d["user"]
        uid = str(user["id"])
        message = emails.render_reminder(d, d["first_name"], mailer.sign(uid))
        outcome = await _deliver(user, {"user_id": uid, "kind": d["kind"], "local_date": d["local_date"],
                                        "detail": d["detail"]}, message)
        result[outcome] += 1
        if outcome == "sent" and d["kind"] == "intro":
            await db.upsert_email_pref(uid, {"intro_sent_at": now.isoformat()})
        await asyncio.sleep(SEND_INTERVAL)


async def broadcast_audience(accounts: list[tuple[dict, dict]], audience: str,
                             now: datetime) -> list[tuple[dict, dict]]:
    subscribed = [(u, p) for u, p in accounts if p["features"]]
    data = await load_data([str(u["id"]) for u, _ in subscribed] if audience != "all" else [])
    out = []
    for u, p in subscribed:
        seen = last_active(u, p, data) if audience != "all" else None
        if reminders.wants_broadcast(u, p, audience, seen, str(u["id"]) in data["plans"], now):
            out.append((u, p))
    return out


async def _send_broadcasts(accounts: list[tuple[dict, dict]], now: datetime, room: int, live: bool,
                           result: Counter) -> None:
    """Announcements drip out on whatever quota reminders leave, oldest first."""
    for b in reversed(await db.list_broadcasts("queued")):
        audience = await broadcast_audience(accounts, b["audience"], now)
        done = {str(r["user_id"]) for r in await db.broadcast_log(b["id"])}
        waiting = [(u, p) for u, p in audience if str(u["id"]) not in done]
        if not waiting:
            if live:
                await db.update_broadcast(b["id"], {"status": "done"}, only_status="queued")
            continue
        batch = [(u, p) for u, p in waiting if reminders.daytime(p, now)][: max(0, room)]
        room -= len(batch)
        result["broadcast_planned"] += len(batch)
        if not live:
            continue
        for user, prefs in batch:
            uid = str(user["id"])
            message = emails.render_broadcast(b["subject"], b["body"], mailer.sign(uid))
            row = {"user_id": uid, "kind": "broadcast", "broadcast_id": b["id"],
                   "local_date": reminders.local_now(prefs, now).date().isoformat()}
            result[f"broadcast_{await _deliver(user, row, message)}"] += 1
            await asyncio.sleep(SEND_INTERVAL)


async def run(now: datetime | None = None) -> dict:
    """One tick. EMAIL_MODE decides whether anything leaves the building."""
    mode = config.EMAIL_MODE
    if mode not in ("dry_run", "live"):
        return {"mode": "off"}
    live = mode == "live"
    if live and not mailer.can_send():
        return {"mode": mode, "error": "RESEND_API_KEY and EMAIL_LINK_SECRET must both be set."}
    now = now or datetime.now(timezone.utc)
    if _lock.locked():
        return {"mode": mode, "error": "A run is already in progress."}
    async with _lock:
        accounts = await load_accounts()
        planned = await plan_reminders(accounts, now)
        today, month = await sent_counts(now)
        chosen = reminders.ration(planned, today, month, config.EMAIL_DAILY_CAP, config.EMAIL_MONTHLY_CAP)
        result: Counter = Counter()
        summary: dict = {"mode": mode, "planned": dict(Counter(d["kind"] for d in planned)),
                         "over_quota": len(planned) - len(chosen)}
        try:
            if live:
                await _send_reminders(chosen, now, result)
                today, month = await sent_counts(now)
            else:
                today, month = today + len(chosen), month + len(chosen)
            _, room = reminders.allowance(today, month, config.EMAIL_DAILY_CAP, config.EMAIL_MONTHLY_CAP)
            await _send_broadcasts(accounts, now, room, live, result)
        except mailer.QuotaExceeded as exc:
            log.warning("email quota reached, stopping this run: %s", exc)
            summary["stopped"] = "quota"
        summary.update(result)
        log.info("email tick: %s", summary)
        return summary
