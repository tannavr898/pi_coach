"""The reminder rules, and the endpoints and hourly run with a faked mailer."""

import asyncio
import base64
import hashlib
import hmac
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import config, db, email_jobs, email_routes, emails, events, mailer, reminders
from app.main import app

# A Wednesday, 4:30pm in New York.
NOW = datetime(2026, 12, 9, 21, 30, tzinfo=timezone.utc)
SUNDAY = NOW + timedelta(days=4)
LAUNCH = date(2026, 1, 1)


def iso(days_ago: float = 0, now: datetime = NOW) -> str:
    return (now - timedelta(days=days_ago)).isoformat()


def snap(now: datetime = NOW, **over) -> dict:
    prefs = reminders.prefs_of(over.pop("prefs", None))
    base = {
        "user": {"id": "u1", "email": "s@example.com", "confirmed": True, "created_at": iso(100, now)},
        "prefs": prefs, "last_active": now - timedelta(days=1),
        "logs": [], "plan": None, "reviews_due": 0, "recap": {}, "untried": [], "chapter": None,
    }
    return {**base, **over}


def sent(kind: str, days_ago: int, now: datetime = NOW, **detail) -> dict:
    return {"kind": kind, "local_date": (now - timedelta(days=days_ago)).date().isoformat(),
            "status": "sent", "detail": detail, "broadcast_id": None}


def decide(s: dict, now: datetime = NOW):
    return reminders.decide(s, now, LAUNCH)


PLAN = {"tasks": [{"title": "Learn pricing", "minutes": 12}], "stage": "District", "days_left": 30}


def test_study_reminder_inside_the_window_only():
    assert decide(snap(plan=PLAN))["kind"] == "study"
    assert decide(snap(plan=PLAN), NOW - timedelta(hours=2)) is None
    assert decide(snap(plan=PLAN, prefs={"send_window": "morning"})) is None


def test_window_follows_the_timezone_across_daylight_saving():
    ny = reminders.prefs_of({"timezone": "America/New_York"})
    assert reminders.in_window(ny, datetime(2026, 12, 9, 21, 0, tzinfo=timezone.utc))
    assert reminders.in_window(ny, datetime(2026, 7, 9, 20, 0, tzinfo=timezone.utc))
    assert not reminders.in_window(ny, datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc))
    tokyo = reminders.prefs_of({"timezone": "Asia/Tokyo"})
    assert reminders.in_window(tokyo, datetime(2026, 12, 9, 7, 30, tzinfo=timezone.utc))
    assert reminders.zone("Not/AZone").key == reminders.DEFAULT_TIMEZONE


@pytest.mark.parametrize("over", [
    {"prefs": {"cadence": "off"}},
    {"prefs": {"suppressed_at": "2026-12-01T00:00:00Z"}},
    {"prefs": {"study": False}},
    {"user": {"id": "u1", "email": "s@example.com", "confirmed": False, "created_at": iso(100)}},
    {"user": {"id": "u1", "email": "s@example.com", "confirmed": True, "created_at": iso(0)}},
])
def test_who_gets_nothing(over):
    assert decide(snap(plan=PLAN, **over)) is None


def test_cadence_gap_and_one_a_day():
    assert decide(snap(plan=PLAN, logs=[sent("study", 1)])) is None
    assert decide(snap(plan=PLAN, logs=[sent("study", 2)]))["kind"] == "study"
    daily = {"cadence": "daily"}
    assert decide(snap(plan=PLAN, prefs=daily, logs=[sent("study", 1)]))["kind"] == "study"
    assert decide(snap(plan=PLAN, prefs=daily, logs=[sent("study", 0)])) is None
    # A failed send isn't retried the same day.
    assert decide(snap(plan=PLAN, prefs=daily, logs=[{**sent("study", 0), "status": "failed"}])) is None


def test_finished_plan_day_is_left_alone():
    assert decide(snap(plan={**PLAN, "tasks": []})) is None


@pytest.mark.parametrize("away,stage", [(3, 3), (6, 3), (7, 7), (14, 14), (30, 30), (36, 30)])
def test_winback_sends_the_highest_stage_reached(away, stage):
    out = decide(snap(plan=PLAN, last_active=NOW - timedelta(days=away)))
    assert (out["kind"], out["detail"]["stage"]) == ("winback", stage)


def test_winback_once_per_absence_then_silence():
    seen = NOW - timedelta(days=9)
    anchor = seen.astimezone(reminders.zone(None)).date().isoformat()
    assert decide(snap(plan=PLAN, last_active=seen, logs=[sent("winback", 2, stage=7, anchor=anchor)])) is None
    # Came back and left again: a new absence starts over.
    stale = [sent("winback", 20, stage=7, anchor="2026-11-01")]
    assert decide(snap(last_active=seen, logs=stale))["detail"]["stage"] == 7
    assert decide(snap(last_active=NOW - timedelta(days=38))) is None


def test_weekly_users_skip_the_day_three_note():
    assert decide(snap(last_active=NOW - timedelta(days=4), prefs={"cadence": "weekly"})) is None


def test_no_plan_gets_reviews_or_a_limited_nudge():
    assert decide(snap(reviews_due=4))["kind"] == "review"
    assert decide(snap())["kind"] == "plan_nudge"
    assert decide(snap(logs=[sent("plan_nudge", 13)])) is None
    assert decide(snap(logs=[sent("plan_nudge", n) for n in (60, 40, 20)])) is None


def test_sunday_recap_and_weekly_users_wait_for_it():
    week = {"roleplays": 2}
    assert decide(snap(SUNDAY, plan=PLAN, recap=week), SUNDAY)["kind"] == "recap"
    assert decide(snap(plan=PLAN, recap=week, prefs={"cadence": "weekly"})) is None


def test_intro_comes_first_for_older_accounts():
    late = date(2026, 12, 1)
    assert reminders.decide(snap(plan=PLAN), NOW, late)["kind"] == "intro"
    assert reminders.decide(snap(plan=PLAN), NOW, None)["kind"] == "intro"
    assert reminders.decide(snap(plan=PLAN, prefs={"intro_sent_at": iso(2)}), NOW, late) is None
    assert reminders.decide(snap(plan=PLAN, prefs={"intro_sent_at": iso(3)}), NOW, late)["kind"] == "study"


def post(pid="p1", due_hours=None, **over) -> dict:
    due = (NOW + timedelta(hours=due_hours)).isoformat() if due_hours is not None else None
    return {"id": pid, "kind": "assignment", "title": "Quiz", "chapter_name": "East High",
            "created_at": iso(1), "unread": True, "done": False, "due_at": due, **over}


def test_due_soon_skips_the_gap_but_not_the_day():
    ch = {"posts": [post(due_hours=10)], "messages": []}
    out = decide(snap(chapter=ch, logs=[sent("study", 1)]))
    assert out["kind"] == "chapter" and out["urgent"] and out["priority"] == 0
    assert decide(snap(chapter=ch, logs=[sent("study", 0)])) is None


def test_chapter_items_are_bundled_and_said_once():
    ch = {"posts": [post(due_hours=-5)], "messages": [iso(0.5)]}
    out = decide(snap(plan=PLAN, chapter=ch))
    assert out["kind"] == "study" and len(out["chapter"]["overdue"]) == 1 and out["chapter"]["messages"] == 1
    again = decide(snap(plan=PLAN, chapter=ch, logs=[sent("study", 2, **out["detail"])]))
    assert again["chapter"] is None
    assert decide(snap(plan=PLAN, chapter=ch, prefs={"chapter": False}))["chapter"] is None


def test_quota_keeps_room_for_urgent_mail():
    mail = [{"priority": 3, "urgent": False} for _ in range(5)] + [{"priority": 0, "urgent": True}]
    assert len(reminders.ration(mail, 0, 0, 90, 2700)) == 6
    assert [e["urgent"] for e in reminders.ration(mail, 74, 0, 90, 2700)] == [True, False]
    assert [e["urgent"] for e in reminders.ration(mail, 80, 0, 90, 2700)] == [True]
    assert reminders.ration(mail, 0, 2700, 90, 2700) == []


def test_broadcasts_reach_only_people_who_opted_in():
    user = snap()["user"]
    assert not reminders.wants_broadcast(user, reminders.prefs_of(None), "all", NOW, False, NOW)
    yes = reminders.prefs_of({"features": True, "cadence": "off"})
    assert reminders.wants_broadcast(user, yes, "all", NOW, True, NOW)
    assert not reminders.wants_broadcast(user, yes, "noplan", NOW, True, NOW)
    assert reminders.wants_broadcast(user, yes, "away14", NOW - timedelta(days=20), True, NOW)


def test_typed_text_is_escaped():
    out = decide(snap(chapter={"posts": [post(title="<script>x</script>", due_hours=5)], "messages": []}))
    message = emails.render_reminder(out, "<b>Sam</b>", "tok")
    assert "/account" in message["text"]
    assert "html" not in message


@pytest.mark.parametrize("kind,data", [
    ("intro", {}), ("study", PLAN), ("review", {"reviews_due": 1}), ("plan_nudge", {}),
    ("recap", {"roleplays": 1, "weak": ["Pricing"], "plan": PLAN}),
    *[("winback", {"stage": s, "untried": ["plan"]}) for s in reminders.WINBACK_STAGES],
])
def test_every_email_renders_without_dashes(kind, data):
    message = emails.render_reminder({"kind": kind, "data": data, "chapter": None}, "", "tok")
    for part in (message["subject"], message["text"]):
        assert not any(chr(code) in part for code in (0x2013, 0x2014))


def test_tokens_cannot_be_forged(monkeypatch):
    monkeypatch.setattr(config, "EMAIL_LINK_SECRET", "s3cret")
    token = mailer.sign("user-1")
    assert mailer.verify(token) == "user-1"
    assert mailer.verify(token.replace("user-1", "user-2")) is None
    assert mailer.verify("user-1.") is None
    monkeypatch.setattr(config, "EMAIL_LINK_SECRET", "")
    assert mailer.verify(token) is None


def test_webhook_signature():
    secret = "whsec_" + base64.b64encode(b"key").decode()
    mac = base64.b64encode(hmac.new(b"key", b"m1.1000.{}", hashlib.sha256).digest()).decode()
    assert email_routes.valid_signature(secret, "m1", "1000", b"{}", f"v1,{mac}", 1000)
    assert not email_routes.valid_signature(secret, "m1", "1000", b"{ }", f"v1,{mac}", 1000)
    assert not email_routes.valid_signature(secret, "m1", "1000", b"{}", f"v1,{mac}", 5000)


def test_protected_endpoints(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(config, "JOB_SECRET", "")
    assert client.post("/api/jobs/email-tick").status_code == 404
    monkeypatch.setattr(config, "JOB_SECRET", "abc")
    assert client.post("/api/jobs/email-tick", headers={"X-Job-Secret": "no"}).status_code == 403
    monkeypatch.setattr(config, "ADMIN_PASSPHRASE", "owner")
    assert client.get("/api/admin/email/status", headers={"X-Admin-Passphrase": "no"}).status_code == 403
    assert client.get("/api/email/prefs").status_code in (401, 503)  # never open to the signed out


class FakeDb:
    """Just enough of db.py for a whole tick."""

    def __init__(self, monkeypatch):
        self.logs, self.prefs, self.mail, self.plan_writes = [], {}, [], 0
        self.users = [{"id": "u1", "email": "s@example.com", "confirmed": True,
                       "created_at": iso(100), "last_sign_in_at": iso(1)}]
        self.tables = {"study_plan": [{
            "user_id": "u1", "event_id": events.event_summaries()[0]["id"],
            "stages": [{"name": "District", "date": "2027-02-01"}], "day_minutes": [30] * 7,
            "goal": "core", "today_date": iso(1)[:10], "today_tasks": [], "history": [],
        }]}

        async def recipients():
            return self.users

        async def rows(table, ids, select, **kw):
            if table == "email_pref":
                return [{"user_id": k, **v} for k, v in self.prefs.items()]
            if table == "email_log":
                return self.logs
            return self.tables.get(table, [])

        async def claim(row):
            if any(r["user_id"] == row["user_id"] and r["local_date"] == row["local_date"] for r in self.logs):
                return None
            self.logs.append({**row, "id": str(len(self.logs)), "status": "claimed", "broadcast_id": None})
            return self.logs[-1]["id"]

        async def update(log_id, fields):
            self.logs[int(log_id)].update(fields)

        async def count(since):
            return len(self.logs)

        async def pref(uid, fields):
            self.prefs.setdefault(uid, {}).update(fields)

        async def send(to, message):
            self.mail.append((to, message["subject"]))
            return "re_1"

        async def none(*a, **k):
            return []

        async def plan_write(*a, **k):
            self.plan_writes += 1

        for name, fn in (("list_email_recipients", recipients), ("rows_for_users", rows), ("claim_email", claim),
                         ("update_email_log", update), ("count_email_since", count), ("upsert_email_pref", pref),
                         ("list_chapters", none), ("list_broadcasts", none), ("upsert_study_plan", plan_write)):
            monkeypatch.setattr(db, name, fn)
        monkeypatch.setattr(mailer, "send", send)
        monkeypatch.setattr(email_jobs, "SEND_INTERVAL", 0)
        monkeypatch.setattr(config, "RESEND_API_KEY", "fake")
        monkeypatch.setattr(config, "EMAIL_LINK_SECRET", "s3cret")
        monkeypatch.setattr(config, "EMAIL_LAUNCH_DATE", "2026-01-01")


def test_tick_sends_once_and_never_writes_the_plan(monkeypatch):
    fake = FakeDb(monkeypatch)
    monkeypatch.setattr(config, "EMAIL_MODE", "live")
    first = asyncio.run(email_jobs.run(NOW))
    assert first["sent"] == 1 and fake.mail[0][1].startswith("Today's plan")
    asyncio.run(email_jobs.run(NOW + timedelta(hours=1)))
    assert len(fake.mail) == 1 and fake.plan_writes == 0


def test_dry_run_sends_and_writes_nothing(monkeypatch):
    fake = FakeDb(monkeypatch)
    monkeypatch.setattr(config, "EMAIL_MODE", "dry_run")
    out = asyncio.run(email_jobs.run(NOW))
    assert out["planned"] == {"study": 1}
    assert fake.mail == [] and fake.logs == [] and fake.prefs == {}


def test_off_does_nothing(monkeypatch):
    monkeypatch.setattr(config, "EMAIL_MODE", "off")
    assert asyncio.run(email_jobs.run(NOW)) == {"mode": "off"}


def test_results_count_returns_within_three_days(monkeypatch):
    now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)

    def at(days_ago):
        return (now - timedelta(days=days_ago)).isoformat()

    log = [
        {"user_id": "a", "kind": "study", "status": "sent", "created_at": at(5)},
        {"user_id": "b", "kind": "study", "status": "sent", "created_at": at(5)},
        {"user_id": "c", "kind": "study", "status": "sent", "created_at": at(1)},
        {"user_id": "d", "kind": "study", "status": "failed", "created_at": at(5)},
    ]
    tables = {"sessions": [{"user_id": "a", "created_at": at(4)}, {"user_id": "b", "created_at": at(1)},
                           {"user_id": "c", "created_at": at(0.5)}]}

    async def fake_log(_since):
        return log

    async def fake_rows(table, ids, select, **kw):
        return tables.get(table, [])

    monkeypatch.setattr(db, "email_log_since", fake_log)
    monkeypatch.setattr(db, "rows_for_users", fake_rows)
    out = asyncio.run(email_jobs.results(now))
    study = out["kinds"][0]
    # a came back inside 3 days; b came back too late; c's email is too new to count.
    assert (study["sent"], study["failed"], study["matured"], study["returned"]) == (3, 1, 2, 1)
