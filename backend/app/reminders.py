"""Who gets which reminder email, and when (pure, no I/O).

email_jobs.py gathers a snapshot of each user and calls `decide`. Everything that
makes this app polite lives here so it can be tested without a database:

- at most one reminder per user per local day, inside their chosen window
- the cadence preset sets the minimum gap between reminders
- someone who has been away gets a win-back email at 3, 7, 14 and 30 days, and
  then nothing at all until they come back
- accounts from before reminders existed get one introduction first
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CADENCES = ("off", "weekly", "few", "daily")
CADENCE_GAP = {"daily": 1, "few": 2, "weekly": 7}
# Local hours [start, end). Several hours wide so a late scheduler still delivers.
WINDOWS = {"morning": (7, 11), "afternoon": (16, 20), "evening": (19, 23)}
DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_PREFS = {
    "cadence": "few", "send_window": "afternoon", "timezone": None,
    "study": True, "inactivity": True, "recap": True, "chapter": True, "features": False,
}

WINBACK_STAGES = (3, 7, 14, 30)
AWAY_DAYS = WINBACK_STAGES[0]
# The day-30 email may run a few days late (caps, downtime). Past this, silence:
# nobody who left months ago is suddenly written to.
SILENT_AFTER = 37
INTRO_GRACE_DAYS = 3
MIN_ACCOUNT_AGE_DAYS = 1
PLAN_NUDGE_EVERY = 14
PLAN_NUDGE_MAX = 3
RECAP_WEEKDAY = 6  # Sunday (date.weekday)
CHAPTER_NEW_DAYS = 7
DUE_SOON_HOURS = 36
OVERDUE_MENTION_DAYS = 7

# Lower sends first when the day's quota is short.
PRIORITY_CHAPTER_URGENT = 0
PRIORITY = {"intro": 1, "winback": 2, "study": 3, "review": 3, "chapter": 3, "plan_nudge": 4, "recap": 5}


def prefs_of(row: dict | None) -> dict:
    """A stored preference row (or none) as a complete set of preferences."""
    row = row or {}
    out = {**row}
    for key, default in DEFAULT_PREFS.items():
        value = row.get(key)
        out[key] = default if value is None else value
    return out


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def parse_ts(raw) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def newest(values) -> datetime | None:
    times = [t for t in (parse_ts(v) for v in values) if t]
    return max(times) if times else None


def local_now(prefs: dict, now: datetime) -> datetime:
    return now.astimezone(zone(prefs.get("timezone")))


def in_window(prefs: dict, now: datetime) -> bool:
    start, end = WINDOWS.get(prefs.get("send_window"), WINDOWS["afternoon"])
    return start <= local_now(prefs, now).hour < end


def due_for_a_look(prefs: dict, now: datetime) -> bool:
    """The cheap test run before loading anyone's data."""
    return prefs.get("cadence") != "off" and not prefs.get("suppressed_at") and in_window(prefs, now)


def _local_date(raw, prefs: dict) -> date | None:
    t = parse_ts(raw)
    return t.astimezone(zone(prefs.get("timezone"))).date() if t else None


def _delivered(logs: list[dict]) -> list[dict]:
    """Reminder rows that count as sent. A claimed row may have gone out."""
    return [r for r in logs if not r.get("broadcast_id") and r.get("status") in ("sent", "claimed")]


def _mentioned(logs: list[dict], key: str) -> set[str]:
    return {str(v) for r in logs for v in (r.get("detail") or {}).get(key) or []}


def chapter_section(chapter: dict | None, logs: list[dict], now: datetime) -> dict | None:
    """What a student's chapter has that an email hasn't told them yet.

    `chapter` is {posts: [{id, kind, title, due_at, created_at, done, unread}],
    messages: [ISO times of unread messages from other people]}.
    """
    if not chapter:
        return None
    said_new, said_due, said_over = (_mentioned(logs, k) for k in ("posts", "due", "overdue"))
    new, due, overdue = [], [], []
    for p in chapter.get("posts") or []:
        pid = str(p["id"])
        created, due_at = parse_ts(p.get("created_at")), parse_ts(p.get("due_at"))
        assignment = p.get("kind") == "assignment" and not p.get("done")
        if assignment and due_at and timedelta(0) < due_at - now <= timedelta(hours=DUE_SOON_HOURS):
            if pid not in said_due:
                due.append(p)
        elif assignment and due_at and due_at <= now:
            if now - due_at <= timedelta(days=OVERDUE_MENTION_DAYS) and pid not in said_over:
                overdue.append(p)
        elif (p.get("unread") and not p.get("done") and pid not in said_new and created
              and now - created <= timedelta(days=CHAPTER_NEW_DAYS)):
            new.append(p)
    told = newest(v for r in logs for v in [(r.get("detail") or {}).get("messages_until")])
    messages = [t for t in (parse_ts(m) for m in chapter.get("messages") or []) if t and (not told or t > told)]
    if not (new or due or overdue or messages):
        return None
    return {"new": new, "due": due, "overdue": overdue, "messages": len(messages),
            "messages_until": max(messages).isoformat() if messages else None}


def _chapter_detail(section: dict | None) -> dict:
    """What to remember so the same thing isn't announced twice."""
    if not section:
        return {}
    detail: dict = {}
    # Anything mentioned as due or overdue has also been announced.
    posts = [str(p["id"]) for k in ("new", "due", "overdue") for p in section[k]]
    if posts:
        detail["posts"] = posts
    for k in ("due", "overdue"):
        if section[k]:
            detail[k] = [str(p["id"]) for p in section[k]]
    if section["messages_until"]:
        detail["messages_until"] = section["messages_until"]
    return detail


def _email(kind: str, today: date, section: dict | None, data: dict | None = None,
           detail: dict | None = None) -> dict:
    urgent = bool(section and (section["due"] or section["overdue"]))
    return {
        "kind": kind,
        "local_date": today.isoformat(),
        "priority": PRIORITY_CHAPTER_URGENT if urgent else PRIORITY[kind],
        "urgent": urgent,
        "chapter": section,
        "data": data or {},
        "detail": {**(detail or {}), **_chapter_detail(section)},
    }


def needs_intro(user: dict, prefs: dict, launch: date | None) -> bool:
    if prefs.get("intro_sent_at"):
        return False
    created = parse_ts(user.get("created_at"))
    return launch is None or not created or created.date() < launch


def decide(snap: dict, now: datetime, launch: date | None) -> dict | None:
    """The one reminder to send this user now, or None.

    snap: {
      user: {id, email, confirmed, created_at},
      prefs: prefs_of(row),
      last_active: datetime | None,
      logs: this user's email_log rows,
      plan: None (no saved plan) | {tasks: [...open today], stage, days_left, missed_yesterday},
      reviews_due: int,
      recap: {roleplays, quizzes, blitzes, flashcards, weak: [names]},
      untried: tools never used, from ("plan", "diagnostic", "blitz", "quiz", "roleplay"),
      chapter: see chapter_section,
    }
    """
    user, prefs = snap["user"], snap["prefs"]
    if not user.get("confirmed") or not user.get("email") or not due_for_a_look(prefs, now):
        return None

    here = local_now(prefs, now)
    today = here.date()
    logs = _delivered(snap.get("logs") or [])
    if any(str(r.get("local_date")) == today.isoformat() for r in snap.get("logs") or [] if not r.get("broadcast_id")):
        return None

    if needs_intro(user, prefs, launch):
        return _email("intro", today, None)
    intro = _local_date(prefs.get("intro_sent_at"), prefs)
    if intro and (today - intro).days < INTRO_GRACE_DAYS:
        return None

    created = parse_ts(user.get("created_at"))
    created_day = created.astimezone(zone(prefs.get("timezone"))).date() if created else today
    if (today - created_day).days < MIN_ACCOUNT_AGE_DAYS:
        return None

    seen = snap.get("last_active") or created
    seen_day = seen.astimezone(zone(prefs.get("timezone"))).date() if seen else created_day
    away = (today - seen_day).days
    if away > SILENT_AFTER:
        return None

    section = chapter_section(snap.get("chapter"), logs, now) if prefs.get("chapter") else None
    past = [date.fromisoformat(str(r["local_date"])) for r in logs]
    since_last = (today - max(past)).days if past else None
    gap_ok = since_last is None or since_last >= CADENCE_GAP.get(prefs["cadence"], 2)
    due_soon = bool(section and section["due"])

    if away >= AWAY_DAYS:
        stages = [s for s in WINBACK_STAGES if s <= away]
        if prefs["cadence"] == "weekly":
            stages = [s for s in stages if s != AWAY_DAYS]
        anchor = seen_day.isoformat()
        sent = [int((r.get("detail") or {}).get("stage") or 0) for r in logs
                if r.get("kind") == "winback" and (r.get("detail") or {}).get("anchor") == anchor]
        if sent and max(sent) >= WINBACK_STAGES[-1]:
            return None
        if prefs.get("inactivity") and stages and max(stages) > max(sent, default=0):
            stage = max(stages)
            return _email("winback", today, section,
                          {"stage": stage, "away": away, "untried": snap.get("untried") or []},
                          {"stage": stage, "anchor": anchor})
        if away <= WINBACK_STAGES[-1] and section and (due_soon or gap_ok):
            return _email("chapter", today, section)
        return None

    if not gap_ok:
        return _email("chapter", today, section) if due_soon else None

    chapter_only = _email("chapter", today, section) if section else None
    sunday = today.weekday() == RECAP_WEEKDAY
    recap = snap.get("recap") or {}
    worked = any(recap.get(k) for k in ("roleplays", "quizzes", "blitzes", "flashcards"))
    # Weekly users get their one email on Sunday, so it is the recap.
    if prefs["cadence"] == "weekly" and prefs.get("recap") and not sunday:
        return chapter_only
    if sunday and prefs.get("recap") and worked:
        return _email("recap", today, section, {**recap, "plan": snap.get("plan")})

    if prefs.get("study"):
        plan = snap.get("plan")
        if plan is not None:
            if plan.get("tasks"):
                return _email("study", today, section, plan)
        elif snap.get("reviews_due"):
            return _email("review", today, section, {"reviews_due": snap["reviews_due"]})
        else:
            nudges = [date.fromisoformat(str(r["local_date"])) for r in logs if r.get("kind") == "plan_nudge"]
            if len(nudges) < PLAN_NUDGE_MAX and (not nudges or (today - max(nudges)).days >= PLAN_NUDGE_EVERY):
                return _email("plan_nudge", today, section)
    return chapter_only


# --- quota ------------------------------------------------------------------

URGENT_RESERVE = 15


def allowance(sent_today: int, sent_month: int, daily_cap: int, monthly_cap: int) -> tuple[int, int]:
    """(sends left for anything, sends left for non-urgent mail)."""
    left = max(0, min(daily_cap - sent_today, monthly_cap - sent_month))
    return left, max(0, min(left, daily_cap - URGENT_RESERVE - sent_today))


def ration(emails: list[dict], sent_today: int, sent_month: int, daily_cap: int, monthly_cap: int) -> list[dict]:
    """The emails that fit, most useful first."""
    left, ordinary = allowance(sent_today, sent_month, daily_cap, monthly_cap)
    out: list[dict] = []
    for e in sorted(emails, key=lambda e: e["priority"]):
        if len(out) >= left:
            break
        if not e["urgent"]:
            if ordinary <= 0:
                continue
            ordinary -= 1
        out.append(e)
    return out


# --- announcements ----------------------------------------------------------

AUDIENCES = ("all", "away14", "noplan")
BROADCAST_HOURS = (8, 21)


def wants_broadcast(user: dict, prefs: dict, audience: str, last_active: datetime | None,
                    has_plan: bool, now: datetime) -> bool:
    """Announcements only ever reach people who opted in, whatever the audience."""
    if not (user.get("confirmed") and user.get("email") and prefs.get("features")) or prefs.get("suppressed_at"):
        return False
    if audience == "away14":
        seen = last_active or parse_ts(user.get("created_at"))
        return bool(seen and (now - seen).days >= 14)
    if audience == "noplan":
        return not has_plan
    return audience == "all"


def daytime(prefs: dict, now: datetime) -> bool:
    return BROADCAST_HOURS[0] <= local_now(prefs, now).hour < BROADCAST_HOURS[1]
