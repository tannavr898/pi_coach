"""Study plan scheduling (pure)."""

from datetime import date, timedelta

from app import courses, plan, terms

TODAY = date(2026, 9, 14)  # a Monday
EVENT = "principles-marketing"


def inputs(days_out=90, minutes=30, goal="core", day_minutes=None, stages=None):
    return {
        "event_id": EVENT,
        "stages": stages or [{"name": "District", "date": (TODAY + timedelta(days=days_out)).isoformat()}],
        "day_minutes": day_minutes or [minutes] * 7,
        "goal": goal,
    }


def full_days(inp, progress=None, weak=None, today=TODAY, **kw):
    course = courses.course_for(inp["event_id"])
    return plan._simulate(course, inp, progress or {}, weak or [], today, **kw)["days"]


def all_tasks(days):
    return [t for d in days for t in d["tasks"]]


def test_no_day_exceeds_its_minutes():
    for minutes in (10, 15, 30, 45, 90):
        for d in full_days(inputs(minutes=minutes)):
            assert d["planned"] <= d["budget"], (minutes, d["date"], d["planned"])


def test_zero_minute_days_stay_empty():
    inp = inputs(day_minutes=[0, 30, 30, 30, 30, 30, 0])
    for d in full_days(inp):
        if d["weekday"] in (0, 6):
            assert d["tasks"] == [], d["date"]


def test_feasible_plan_schedules_every_core_term_before_the_competition():
    inp = inputs(days_out=120, minutes=60)
    p = plan.build_plan(inp, {}, [], TODAY)
    assert p["feasibility"]["status"] == "on_track"
    stage = TODAY + timedelta(days=120)
    learned = [t for d in full_days(inp) if d["date"] < stage for task in d["tasks"]
               if task["kind"] in ("learn", "weak") for t in task["term_ids"]]
    core = courses.course_term_ids(EVENT, "core")
    assert sorted(learned) == sorted(core)  # each exactly once


def test_learning_follows_course_order():
    learned = [t for task in all_tasks(full_days(inputs(days_out=120, minutes=60)))
               if task["kind"] == "learn" for t in task["term_ids"]]
    assert learned == courses.course_term_ids(EVENT, "core")


def test_infeasible_plan_is_honest_about_it():
    p = plan.build_plan(inputs(days_out=20, minutes=10), {}, [], TODAY)
    f = p["feasibility"]
    assert f["status"] == "behind"
    assert f["core_by_first_stage"] < f["core_remaining"]
    assert f["needed_minutes_per_day"] is None or f["needed_minutes_per_day"] > 10


def test_needed_minutes_actually_finishes_in_time():
    p = plan.build_plan(inputs(days_out=40, minutes=10), {}, [], TODAY)
    needed = p["feasibility"]["needed_minutes_per_day"]
    assert needed
    again = plan.build_plan(inputs(days_out=40, minutes=needed), {}, [], TODAY)
    assert again["feasibility"]["status"] in ("on_track", "tight")


def test_taper_days_have_no_new_material_and_a_mock():
    stage = TODAY + timedelta(days=60)
    for d in full_days(inputs(days_out=60, minutes=45)):
        if 0 < (stage - d["date"]).days <= plan.TAPER_DAYS:
            kinds = {t["kind"] for t in d["tasks"]}
            assert d["phase"] == "taper"
            assert not kinds & {"learn", "weak"}
            assert "mock" in kinds


def test_competition_day_is_empty():
    stage = TODAY + timedelta(days=30)
    day = next(d for d in full_days(inputs(days_out=30)) if d["date"] == stage)
    assert day["phase"] == "competition" and day["tasks"] == [] and day["stage"] == "District"


def test_review_waits_for_its_interval():
    core = courses.course_term_ids(EVENT, "core")
    due, not_due = core[0], core[1]
    progress = {
        due: {"status": "known", "correct_count": 1, "last_seen": TODAY - timedelta(days=3)},
        not_due: {"status": "known", "correct_count": 1, "last_seen": TODAY - timedelta(days=2)},
    }
    p = plan.build_plan(inputs(minutes=60), progress, [], TODAY)
    reviewed = {t for task in p["today"]["tasks"] if task["kind"] == "review" for t in task["term_ids"]}
    assert due in reviewed and not_due not in reviewed


def test_review_interval_widens():
    assert plan.review_interval(1) < plan.review_interval(2) < plan.review_interval(5)


def test_weak_skills_jump_the_queue():
    core = courses.course_term_ids(EVENT, "core")
    late = core[-1]
    crit = terms.get_term(late)["criterion_id"]
    weak = [{"criterion_id": crit, "name": "Late skill"}]
    p = plan.build_plan(inputs(minutes=30), {}, weak, TODAY)
    first = next(t for t in p["today"]["tasks"] if t["kind"] in ("learn", "weak"))
    assert first["kind"] == "weak" and late in first["term_ids"]


def test_missed_days_reschedule_instead_of_vanishing():
    inp = inputs(days_out=150, minutes=45)
    later = TODAY + timedelta(days=10)
    stage = TODAY + timedelta(days=150)
    learned = {t for d in full_days(inp, today=later) if d["date"] < stage
               for task in d["tasks"] if task["kind"] == "learn" for t in task["term_ids"]}
    assert learned == set(courses.course_term_ids(EVENT, "core"))


def test_known_terms_are_not_relearned():
    core = courses.course_term_ids(EVENT, "core")
    progress = {t: {"status": "known", "correct_count": 3, "last_seen": TODAY} for t in core[:20]}
    learned = {t for task in all_tasks(full_days(inputs(days_out=120, minutes=60), progress))
               if task["kind"] == "learn" for t in task["term_ids"]}
    assert not learned & set(core[:20])


def test_past_stages_are_skipped():
    stages = [
        {"name": "District", "date": (TODAY - timedelta(days=10)).isoformat()},
        {"name": "State", "date": (TODAY + timedelta(days=60)).isoformat()},
    ]
    p = plan.build_plan(inputs(stages=stages), {}, [], TODAY)
    assert p["stages"][0]["past"] and not p["stages"][1]["past"]
    assert p["today"]["phase"] == "learn"
    assert "State" in p["feasibility"]["message"]


def test_goal_all_adds_the_extended_tier_after_core():
    learned = [t for task in all_tasks(full_days(inputs(days_out=300, minutes=90, goal="all")))
               if task["kind"] == "learn" for t in task["term_ids"]]
    core = courses.course_term_ids(EVENT, "core")
    ext = courses.course_term_ids(EVENT, "extended")
    assert learned[: len(core)] == core
    assert set(learned[len(core):]) == set(ext)


def test_plan_is_deterministic():
    assert plan.build_plan(inputs(), {}, [], TODAY) == plan.build_plan(inputs(), {}, [], TODAY)


def test_every_drill_fits_one_blitz():
    for task in all_tasks(full_days(inputs(days_out=200, minutes=120))):
        assert len(task["term_ids"]) <= plan.TERMS_PER_BLITZ


def test_short_days_still_get_roleplays():
    kinds = [t["kind"] for t in all_tasks(full_days(inputs(days_out=90, minutes=15)))]
    assert "roleplay" in kinds


def test_frozen_today_is_kept():
    p = plan.build_plan(inputs(), {}, [], TODAY)
    frozen = p["today"]["tasks"]
    # Finishing a task must not pull the next unit into today.
    done = {t: {"status": "known", "correct_count": 1, "last_seen": TODAY} for t in frozen[0]["term_ids"]}
    again = plan.build_plan(inputs(), done, [], TODAY, frozen_today=frozen)
    assert [t["id"] for t in again["today"]["tasks"]] == [t["id"] for t in frozen]
    assert not set(frozen[0]["term_ids"]) & {x for d in again["days"][1:] for t in d["tasks"]
                                               if t["kind"] == "learn" for x in t["term_ids"]}


def test_learn_task_needs_proof_not_flips():
    task = {"id": "x", "kind": "learn", "term_ids": ["a", "b"]}
    flipped = {"a": {"status": "learning"}, "b": {"status": "learning"}}
    s = plan.task_status(task, flipped, 0, TODAY)
    assert not s["done"] and s["seen"] == 2
    proven = {"a": {"status": "known"}, "b": {"status": "known"}}
    assert plan.task_status(task, proven, 0, TODAY)["done"]


def test_rollover_scores_yesterday():
    yesterday = TODAY - timedelta(days=1)
    p = plan.build_plan(inputs(), {}, [], yesterday)
    tasks = p["today"]["tasks"]
    learn = next(t for t in tasks if t["kind"] in ("learn", "weak"))
    progress = {t: {"status": "known", "correct_count": 1, "last_seen": yesterday} for t in learn["term_ids"]}
    hist = plan.rollover([], yesterday, tasks, progress, [])
    assert hist == [{"date": yesterday.isoformat(), "planned": len(tasks), "done": 1}]
    # Rolling the same day twice doesn't double-count it.
    assert plan.rollover(hist, yesterday, tasks, progress, []) == hist


def test_local_date_uses_the_browser_offset():
    # 02:00 UTC is still the previous evening in UTC-5 (getTimezoneOffset = 300).
    assert plan.local_date_of("2026-09-13T02:00:00.123456+00:00", 300) == date(2026, 9, 12)
    assert plan.local_date_of("2026-09-13T02:00:00Z", -60) == date(2026, 9, 13)
    assert plan.local_date_of("garbage", 0) is None


def test_runway_phases_and_calendar_cover_the_horizon():
    p = plan.build_plan(inputs(days_out=60, minutes=30), {}, [], TODAY)
    runs = p["phases"]
    assert runs[0]["start_day"] == 0 and runs[-1]["end_day"] == 61
    assert all(a["end_day"] == b["start_day"] for a, b in zip(runs, runs[1:]))
    assert runs[-1]["phase"] == "taper"
    comp = [c for c in p["calendar"] if c["kind"] == "competition"]
    assert comp == [{"date": (TODAY + timedelta(days=60)).isoformat(), "kind": "competition",
                     "minutes": 0, "summary": "District competition"}]
    assert all(c["minutes"] > 0 for c in p["calendar"] if c["kind"] == "study")


def test_validation_messages():
    assert plan.validate_inputs(inputs(), TODAY) is None
    assert "after today" in plan.validate_inputs(inputs(days_out=0), TODAY)
    assert "at least one day" in plan.validate_inputs(inputs(minutes=0), TODAY)
    assert "within about a year" in plan.validate_inputs(inputs(days_out=500), TODAY)
    assert plan.validate_inputs({**inputs(), "event_id": "nope"}, TODAY)


# --- practice tests ---------------------------------------------------------
# The written cluster exam is half of competing and nothing else in the plan
# rehearses it. A practice test costs nothing to serve (the bank is pre-generated),
# which is why it can run on a tighter cadence than a role-play.


def test_the_plan_schedules_practice_tests():
    kinds = [t["kind"] for t in all_tasks(full_days(inputs(days_out=60, minutes=45)))]
    assert "quiz" in kinds


def test_practice_tests_keep_their_cadence_while_there_is_still_material():
    """Spaced out during learn and sharpen. The taper is deliberately exempt: in
    the last few days a daily test is the point, and it costs nothing to run."""
    days = [d for d in full_days(inputs(days_out=60, minutes=45)) if d["phase"] != "taper"]
    dates = [d["date"] for d in days for t in d["tasks"] if t["kind"] == "quiz"]
    assert len(dates) >= 2
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    assert min(gaps) >= min(plan.QUIZ_EVERY.values()), gaps


def test_practice_tests_carry_no_terms_because_they_span_the_cluster():
    """A scheduled test rehearses the cluster exam, which is wider than any deck
    in the plan. The client reads the empty list as "draw from the cluster"."""
    for t in all_tasks(full_days(inputs(days_out=60, minutes=45))):
        if t["kind"] == "quiz":
            assert t["term_ids"] == []
            assert t["tier"] in ("state", "icdc")


def test_the_taper_rehearses_both_halves_of_competing():
    stage = TODAY + timedelta(days=60)
    tapers = [d for d in full_days(inputs(days_out=60, minutes=45))
              if 0 < (stage - d["date"]).days <= plan.TAPER_DAYS]
    assert tapers
    for d in tapers:
        kinds = {t["kind"] for t in d["tasks"]}
        assert {"mock", "quiz"} <= kinds, (d["date"], kinds)
        # Late tests are ICDC difficulty: the taper is not the time for recognition.
        assert all(t["tier"] == "icdc" for t in d["tasks"] if t["kind"] == "quiz")


def test_a_short_day_is_not_spent_entirely_on_a_practice_test():
    """The budget guard has to hold for the new task like every other one."""
    for d in full_days(inputs(days_out=90, minutes=10)):
        assert d["planned"] <= d["budget"], (d["date"], d["planned"], d["budget"])


def test_practice_tests_appear_in_the_calendar_export():
    days = full_days(inputs(days_out=60, minutes=45))
    assert any("Practice test" in c["summary"] for c in plan._calendar(days))


def test_a_previewed_plan_survives_the_response_model():
    """The scheduling tests call _simulate directly, which skips the response
    model entirely. Adding a task kind without widening PlanTask.kind therefore
    passed every one of them and 500'd the real endpoint, so this goes through
    the route the browser actually uses."""
    from fastapi.testclient import TestClient

    from app.main import app

    body = {
        "event_id": EVENT,
        "stages": [{"name": "District", "date": (date.today() + timedelta(days=45)).isoformat()}],
        "day_minutes": [0, 30, 30, 30, 30, 30, 0],
        "goal": "core",
    }
    r = TestClient(app).post("/api/plan/preview", json=body)
    assert r.status_code == 200, r.text
    kinds = {t["kind"] for d in r.json()["days"] for t in d["tasks"]}
    assert "quiz" in kinds, kinds


# --- role-plays with a real person ---------------------------------------------


def live_days(days, before=None):
    return [d["date"] for d in days for t in d["tasks"] if t["kind"] == "live" and (before is None or d["date"] < before)]


def test_a_full_runway_schedules_eight_live_role_plays_before_the_competition():
    stage = TODAY + timedelta(days=90)
    got = live_days(full_days(inputs(days_out=90)), before=stage)
    assert len(got) == 8, got


def test_a_shorter_runway_still_aims_for_at_least_six():
    for days_out in (30, 45, 60):
        stage = TODAY + timedelta(days=days_out)
        got = live_days(full_days(inputs(days_out=days_out)), before=stage)
        assert 6 <= len(got) <= 8, (days_out, got)


def test_live_role_plays_are_spread_out_and_never_on_consecutive_days():
    got = live_days(full_days(inputs(days_out=90)))
    gaps = [(b - a).days for a, b in zip(got, got[1:])]
    assert min(gaps) >= plan.LIVE_MIN_GAP, gaps
    assert max(gaps) - min(gaps) <= 1, gaps  # evenly spaced, not bunched at one end


def test_the_first_live_role_play_gives_a_few_days_notice():
    got = live_days(full_days(inputs(days_out=90)))
    assert (got[0] - TODAY).days == plan.FIRST_LIVE_AFTER


def test_reported_live_role_plays_count_toward_the_target():
    done = [TODAY - timedelta(days=n) for n in (20, 13, 6)]
    stage = TODAY + timedelta(days=90)
    got = live_days(full_days(inputs(days_out=90), live=done), before=stage)
    assert len(got) == 5, got
    p = plan.build_plan(inputs(days_out=90), {}, [], TODAY, live=done)
    assert (p["live_done"], p["live_target"]) == (3, 8)


def test_a_skipped_live_role_play_pulls_the_rest_closer_instead_of_dropping_one():
    """Nothing done with forty days left still plans the whole target."""
    early = live_days(full_days(inputs(days_out=90)))
    late_today = TODAY + timedelta(days=50)
    inp = inputs(stages=[{"name": "District", "date": (TODAY + timedelta(days=90)).isoformat()}])
    late = live_days(full_days(inp, today=late_today))
    assert len(late) >= 6
    assert (late[1] - late[0]).days < (early[1] - early[0]).days


def test_a_live_day_replaces_the_solo_role_play_and_respects_the_budget():
    for minutes in (10, 20, 30, 60):
        for d in full_days(inputs(days_out=90, minutes=minutes)):
            kinds = [t["kind"] for t in d["tasks"]]
            if "live" in kinds:
                assert "roleplay" not in kinds, d["date"]
            assert d["planned"] <= d["budget"], (minutes, d["date"])


def test_no_live_role_plays_in_the_taper_or_on_competition_day():
    stage = TODAY + timedelta(days=90)
    for d in full_days(inputs(days_out=90)):
        if d["phase"] in ("taper", "competition"):
            assert all(t["kind"] != "live" for t in d["tasks"]), d["date"]
    assert stage not in live_days(full_days(inputs(days_out=90)))


def test_a_live_task_is_done_only_when_the_student_reports_it():
    task = plan._task("live", TODAY, "Role-play with a real person", "", 20)
    assert not plan.overlay_status([task], {}, [TODAY], TODAY)[0]["done"]  # a solo rep does not tick it
    assert plan.overlay_status([task], {}, [], TODAY, [TODAY])[0]["done"]


def test_live_dates_reads_only_live_activity_rows():
    rows = [{"kind": "quiz", "created_at": "2026-09-10T15:00:00Z"},
            {"kind": "live", "created_at": "2026-09-12T15:00:00Z"}]
    assert plan.live_dates(rows, 0) == [date(2026, 9, 12)]


def test_live_role_plays_survive_the_response_model():
    from fastapi.testclient import TestClient

    from app.main import app

    body = {
        "event_id": EVENT,
        "stages": [{"name": "District", "date": (date.today() + timedelta(days=45)).isoformat()}],
        "day_minutes": [30] * 7,
        "goal": "core",
    }
    r = TestClient(app).post("/api/plan/preview", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["live_target"] >= 6
    assert any(t["kind"] == "live" for d in r.json()["days"] for t in d["tasks"])


# --- task clock and second tries ------------------------------------------------


def _learn_task(minutes=30, day=TODAY):
    p = plan.build_plan(inputs(minutes=minutes), {}, [], day)
    return next(t for t in p["today"]["tasks"] if t["kind"] == "learn" and len(t["term_ids"]) > 1)


def test_nothing_can_be_set_aside_before_the_clock_or_two_misses():
    task = _learn_task()
    tid = task["term_ids"][0]
    once = plan.record_study(task, 60, [{"term_id": tid, "verdict": "missed"}])
    assert not plan.task_status(once, {}, 0, TODAY)["can_set_aside"]
    assert plan.set_aside(once, {}, TODAY)["deferred_ids"] == []


def test_two_misses_set_aside_only_that_term():
    task = _learn_task()
    tid = task["term_ids"][0]
    for verdict in ("missed", "partial"):
        task = plan.record_study(task, 30, [{"term_id": tid, "verdict": verdict}])
    status = plan.task_status(task, {}, 0, TODAY)
    assert status["can_set_aside"] and status["stuck_ids"] == [tid] and not status["time_up"]
    after = plan.set_aside(task, {}, TODAY)
    assert after["deferred_ids"] == [tid]
    assert not plan.task_status(after, {}, 0, TODAY)["done"]  # the rest still to do


def test_time_up_sets_aside_the_unproven_terms_and_counts_the_task_done():
    task = _learn_task()
    proven = task["term_ids"][0]
    prog = {proven: {"status": "known", "correct_count": 1, "last_seen": TODAY}}
    task = plan.record_study(task, task["minutes"] * 60, [])
    after = plan.set_aside(task, prog, TODAY)
    assert after["deferred_ids"] == task["term_ids"][1:]
    status = plan.task_status(after, prog, 0, TODAY)
    assert status["done"] and status["progress_done"] == 1  # done, but not called proven
    assert not status["can_set_aside"]


def test_reported_seconds_are_capped_and_foreign_terms_ignored():
    task = plan.record_study(_learn_task(), 10**9, [{"term_id": "nope", "verdict": "missed"}])
    assert task["spent_seconds"] == plan.MAX_REPORT_SECONDS and task["misses"] == {}


def test_set_aside_terms_lead_the_next_study_day_as_a_second_try():
    task = _learn_task()
    task = plan.set_aside(plan.record_study(task, task["minutes"] * 60, []), {}, TODAY)
    prog = {t: {"status": "learning", "correct_count": 0, "last_seen": TODAY} for t in task["term_ids"]}
    carry = plan.carry_over([task], {}, prog)
    assert set(carry) == set(task["term_ids"]) and set(carry.values()) == {1}

    tomorrow = TODAY + timedelta(days=1)
    p = plan.build_plan(inputs(), prog, [], tomorrow, carry=carry)
    first = p["today"]["tasks"][0]
    assert first["kind"] == "retry" and set(first["term_ids"]) <= set(carry)
    assert first["reteach_ids"] == []
    assert p["today"]["planned"] <= p["today"]["budget"]
    # second tries never take much more than half the day
    retry_minutes = sum(t["minutes"] for t in p["today"]["tasks"] if t["kind"] == "retry")
    assert retry_minutes <= max(plan._learn_cost(1), p["today"]["budget"] // 2)
    # and none of those terms is also scheduled as new material
    retried = {t for x in p["today"]["tasks"] if x["kind"] == "retry" for t in x["term_ids"]}
    new = {t for x in p["today"]["tasks"] if x["kind"] == "learn" for t in x["term_ids"]}
    assert not retried & new


def test_a_second_set_aside_asks_for_a_re_read():
    task = _learn_task()
    tid = task["term_ids"][0]
    p = plan.build_plan(inputs(), {}, [], TODAY + timedelta(days=1), carry={tid: 2})
    first = p["today"]["tasks"][0]
    assert first["kind"] == "retry" and first["reteach_ids"] == [tid]


def test_second_tries_survive_a_rest_day():
    rest = inputs(day_minutes=[0, 30, 30, 30, 30, 30, 30])  # Sundays off
    sunday = TODAY + timedelta(days=6)
    tid = _learn_task()["term_ids"][0]
    p = plan.build_plan(rest, {}, [], sunday, carry={tid: 1})
    stored = plan.pack_day(p["today"]["tasks"], {tid: 1})
    tasks, carry = plan.unpack_day(stored)
    assert carry == {tid: 1}
    assert plan.carry_over(tasks, carry, {}) == {tid: 1}
    monday = plan.build_plan(rest, {}, [], sunday + timedelta(days=1), carry=carry)
    assert monday["today"]["tasks"][0]["term_ids"][0] == tid


def test_proven_terms_drop_out_of_the_second_try_list():
    tid = _learn_task()["term_ids"][0]
    assert plan.carry_over([], {tid: 1}, {tid: {"status": "known"}}) == {}


def test_frozen_today_forecasts_set_aside_terms_for_tomorrow():
    p = plan.build_plan(inputs(), {}, [], TODAY)
    frozen = p["today"]["tasks"]
    i = next(i for i, t in enumerate(frozen) if t["kind"] == "learn")
    frozen[i] = plan.set_aside(plan.record_study(frozen[i], frozen[i]["minutes"] * 60, []), {}, TODAY)
    again = plan.build_plan(inputs(), {}, [], TODAY, frozen_today=frozen)
    tomorrow = again["days"][1]["tasks"][0]
    assert tomorrow["kind"] == "retry" and set(tomorrow["term_ids"]) <= set(frozen[i]["deferred_ids"])


def test_old_snapshots_without_the_new_fields_still_load():
    old = [{"id": "x", "kind": "learn", "term_ids": ["a"], "minutes": 7, "title": "t"}]
    assert plan.unpack_day(old) == (old, {})
    s = plan.task_status(old[0], {}, 0, TODAY)
    assert not s["done"] and not s["can_set_aside"]


def test_a_previewed_second_try_survives_the_response_model():
    from app.schemas import PlanResponse

    tid = _learn_task()["term_ids"][0]
    built = plan.build_plan(inputs(), {}, [], TODAY, carry={tid: 1})
    assert PlanResponse(**built, saved=True, history=[]).today.tasks[0].kind == "retry"


def test_endpoints_carry_a_set_aside_term_to_the_next_day(monkeypatch):
    """Load today, study past the clock, set the rest aside, then load tomorrow."""
    from fastapi.testclient import TestClient

    from app import config, db
    from app.auth import current_user
    from app.main import app

    today = date.today()
    row = {**inputs(), "stages": [{"name": "District", "date": (today + timedelta(days=90)).isoformat()}],
           "today_date": None, "today_tasks": None, "history": []}

    async def get_plan(_uid):
        return dict(row)

    async def upsert(_uid, fields):
        row.update(fields)

    async def nothing(*_a, **_k):
        return []

    monkeypatch.setattr(config, "has_supabase", lambda: True)
    for name, fn in (("get_study_plan", get_plan), ("upsert_study_plan", upsert),
                     ("list_study_progress", nothing), ("list_sessions", nothing),
                     ("list_activity", nothing), ("list_diagnostics", nothing)):
        monkeypatch.setattr(db, name, fn)
    app.dependency_overrides[current_user] = lambda: {"id": "u1"}
    try:
        client = TestClient(app)
        q = {"local_date": today.isoformat()}
        first = client.get("/api/plan", params=q).json()["today"]["tasks"]
        task = next(t for t in first if t["kind"] == "learn")
        body = {"task_id": task["id"], "seconds": task["minutes"] * 60, "set_aside": "all",
                "results": [{"term_id": task["term_ids"][0], "verdict": "missed"}]}
        assert client.post("/api/plan/task", params=q, json=body).json() == {"ok": True}
        again = client.get("/api/plan", params=q).json()["today"]["tasks"]
        mine = next(t for t in again if t["id"] == task["id"])
        assert mine["done"] and mine["deferred_ids"] == task["term_ids"]

        tomorrow = {"local_date": (today + timedelta(days=1)).isoformat()}
        nxt = client.get("/api/plan", params=tomorrow).json()
        lead = nxt["today"]["tasks"][0]
        assert lead["kind"] == "retry" and set(lead["term_ids"]) <= set(task["term_ids"])
        assert nxt["history"][-1]["done"] >= 1  # the set-aside task counted
        # yesterday's list can no longer be changed
        assert client.post("/api/plan/task", params=q, json=body).json() == {"ok": False}
    finally:
        app.dependency_overrides.pop(current_user, None)
