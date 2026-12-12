"""Email wording (pure): a decision from reminders.py in, subject and plain text
out. Every email is a short note from a person that ends in one link. Anything a
person typed (names, chapter titles, an announcement body) is plain text, so
there is nothing to escape."""

from __future__ import annotations

from . import config


def link(path: str, campaign: str) -> str:
    return f"{config.SITE_URL}{path}?utm_source=email&utm_campaign={campaign}"


def preferences_url(token: str, off: str = "") -> str:
    return f"{config.SITE_URL}/email-preferences?t={token}" + (f"&off={off}" if off else "")


def account_url() -> str:
    return f"{config.SITE_URL}/account"


def one_click_url(token: str, which: str) -> str:
    return f"{config.SITE_URL}/api/email/unsubscribe?t={token}&list={which}"


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _one_line(text: str, limit: int = 120) -> str:
    return " ".join(str(text or "").split())[:limit]


def _countdown(plan: dict) -> str:
    stage, days = plan.get("stage"), plan.get("days_left")
    if not stage or days is None:
        return ""
    return f"{_plural(days, 'day')} until {_one_line(stage, 40)}."


_TOOLS = {
    "plan": ("A study plan turns your competition date into a short list for each day.", "Make a study plan", "/study"),
    "diagnostic": ("A 30 question diagnostic shows which areas to work on first.", "Take the diagnostic", "/study"),
    "blitz": ("Mastery Blitz checks five terms in about five minutes.", "Try a Blitz", "/study"),
    "quiz": ("A knowledge check is a quick rehearsal for the written exam.", "Take a quiz", "/study"),
    "roleplay": ("A typed role-play takes a few minutes and gives you feedback on every skill.",
                 "Try a role-play", "/practice"),
}
_FLASHCARDS = ("A short flashcard round is the easiest way back in.", "Study flashcards", "/study")


def _tool(untried: list[str], preferred: tuple[str, ...], fallback: tuple[str, str, str]) -> tuple[str, str, str]:
    """A helpful thing this person hasn't tried yet, in order of preference."""
    return next((_TOOLS[key] for key in preferred if key in untried), fallback)


def _message(subject: str, paragraphs: list[str], lead: str, path: str,
             items: list[str] | None = None, after: list[str] | None = None) -> dict:
    return {"subject": subject, "paragraphs": paragraphs, "items": items or [], "after": after or [],
            "lead": lead, "path": path}


def _intro(data: dict) -> dict:
    return _message(
        "Practice reminders are coming to PI Coach",
        ["In a few days PI Coach will start sending short practice reminders: your study plan tasks for the "
         "day, a weekly recap, chapter assignments, and a note if you've been away. You'll never get more "
         "than one a day.",
         "If you'd like fewer, or none, you can change that before they start:"],
        "", "")


def _study(data: dict) -> dict:
    tasks = data.get("tasks") or []
    minutes = sum(int(t.get("minutes") or 0) for t in tasks)
    count = _countdown(data)
    opener = f"{count[:-1]}. " if count else ""
    paragraphs = [f"{opener}Here's what's on your plan today"
                  + (f", about {minutes} minutes:" if minutes else ":")]
    after = ["Yesterday's list slipped a little. That's fine, your plan already adjusted."] \
        if data.get("missed_yesterday") else []
    items = [f"{_one_line(t.get('title'))} ({t.get('minutes', 0)} min)" for t in tasks[:6]]
    stage, days = data.get("stage"), data.get("days_left")
    subject = f"Today's plan: {_plural(len(tasks), 'task')}"
    if stage and days is not None:
        subject += f", {_plural(days, 'day')} to {_one_line(stage, 40)}"
    return _message(subject, paragraphs, "Small steps add up. Start here:", "/study", items, after)


def _review(data: dict) -> dict:
    n = data.get("reviews_due", 0)
    return _message(
        f"{_plural(n, 'term')} {'is' if n == 1 else 'are'} ready for a quick review",
        [f"{_plural(n, 'term')} you learned {'is' if n == 1 else 'are'} due for another look. "
         "A few minutes now is what makes them stick:"],
        "", "/study")


def _plan_nudge(data: dict) -> dict:
    return _message(
        "What's your plan for competition?",
        ["Pick your event and your competition date, and PI Coach will lay out flashcards, quizzes and "
         "role-plays day by day. It reshuffles if you miss a day.",
         "It takes a couple of minutes to set up:"],
        "", "/study")


def _recap(data: dict) -> dict:
    counts = (("roleplays", "role-play", None), ("quizzes", "quiz", "quizzes"),
              ("blitzes", "Blitz round", None), ("flashcards", "flashcard", None))
    done = [_plural(data[key], one, many) for key, one, many in counts if data.get(key)]
    if len(done) > 1:
        summary = ", ".join(done[:-1]) + " and " + done[-1]
    else:
        summary = "".join(done)
    subject = "Your week: " + " and ".join(done[:2]) if done else "Your week on PI Coach"
    paragraphs = [f"Nice work this week. You finished {summary}." if summary else "Nice work this week."]
    notes = []
    if data.get("weak"):
        notes.append("Worth working on next: " + ", ".join(_one_line(w, 60) for w in data["weak"][:3]) + ".")
    notes.append(_countdown(data.get("plan") or {}))
    paragraphs.append(" ".join(n for n in notes if n))
    return _message(subject, [p for p in paragraphs if p], "Keep it going:", "/study")


_TOOLS = {
    "plan": ("A study plan turns your competition date into a short list for each day, so you never have "
             "to decide what to do:", "/study"),
    "diagnostic": ("A 30 question diagnostic shows which areas to work on first:", "/study"),
    "blitz": ("Mastery Blitz checks five terms in about five minutes:", "/study"),
    "quiz": ("A knowledge check is a quick rehearsal for the written exam:", "/study"),
    "roleplay": ("A typed role-play takes a few minutes and gives you feedback on every skill:", "/practice"),
}
_FLASHCARDS = ("A short flashcard round is the easiest way back in, and five minutes is enough to keep "
               "what you've learned fresh:", "/study")


def _tool(untried: list[str], preferred: tuple[str, ...], fallback: tuple[str, str]) -> tuple[str, str]:
    """A helpful thing this person hasn't tried yet, in order of preference."""
    return next((_TOOLS[key] for key in preferred if key in untried), fallback)


def _winback(data: dict) -> dict:
    stage, untried = data.get("stage"), data.get("untried") or []
    if stage == 3:
        text, path = _tool(untried, (), _FLASHCARDS)
        return _message("Got 5 minutes?", [text], "", path)
    if stage == 7:
        text, path = _tool(untried, ("plan", "diagnostic", "blitz", "quiz", "roleplay"), _FLASHCARDS)
        return _message("A quick way back in", ["It's been about a week. " + text], "", path)
    if stage == 14:
        text, path = _tool(untried, ("roleplay", "blitz", "quiz", "diagnostic"), _TOOLS["roleplay"])
        return _message("One rep is all it takes",
                        ["It's been two weeks, and you don't need to catch up on anything. " + text], "", path)
    return _message("Last note for now",
                    ["It's been about a month, so this is the last reminder until you're back. "
                     "Your progress is saved whenever you want it:"], "", "/practice")


def _chapter(section: dict) -> dict:
    """A chapter email on its own: the lines under it are the whole message."""
    if section.get("due"):
        subject = "Your chapter assignment is due soon"
    elif section.get("overdue"):
        subject = "Your chapter assignment is past due"
    elif section.get("new"):
        subject = "New from your chapter"
    else:
        subject = "You have a new chapter message"
    return _message(subject, [], "Open your chapter:", "/chapter")


_BUILDERS = {"intro": _intro, "study": _study, "review": _review, "plan_nudge": _plan_nudge,
             "recap": _recap, "winback": _winback}


def _chapter_lines(section: dict | None) -> list[str]:
    if not section:
        return []
    out = []
    for key, label in (("due", "Due soon"), ("overdue", "Past due"), ("new", "New")):
        for p in section.get(key) or []:
            out.append(f"{label}: {_one_line(p.get('title'))} ({_one_line(p.get('chapter_name'), 60)})")
    n = section.get("messages") or 0
    if n:
        out.append(f"{_plural(n, 'unread message')} from your chapter")
    return out[:10]


def _finish(subject: str, blocks: list[list[str]], token: str, which: str, note: str) -> dict:
    """Blocks are groups of lines; a blank line goes between groups."""
    footer = [note, f"Change how often, or stop these emails: {account_url()}"]
    if config.MAILING_ADDRESS:
        footer.append(config.MAILING_ADDRESS)
    parts = ["\n".join(b) for b in blocks if b] + ["--\n" + "\n".join(footer)]
    return {"subject": subject, "text": "\n\n".join(parts), "unsubscribe": one_click_url(token, which)}


def render_reminder(email: dict, first_name: str, token: str) -> dict:
    kind, section = email["kind"], email.get("chapter")
    content = _BUILDERS[kind](email.get("data") or {}) if kind in _BUILDERS else _chapter(section or {})
    name = _one_line(first_name, 40)
    blocks: list[list[str]] = [[f"Hi {name}," if name else "Hi,"]]
    blocks += [[p] for p in content["paragraphs"] if p]
    if content["items"]:
        blocks.append([f"- {i}" for i in content["items"]])
    blocks += [[p] for p in content["after"] if p]
    lines = _chapter_lines(section)
    if lines:
        blocks.append((["From your chapter:"] if kind != "chapter" else []) + [f"- {x}" for x in lines])
    # The introduction points at account settings, where reminders are changed.
    url = account_url() if kind == "intro" else link(content["path"], kind)
    lead = content["lead"]
    blocks.append([f"{lead} {url}" if lead else url])
    if lines and kind != "chapter":
        blocks.append([f"Your chapter: {link('/chapter', kind)}"])
    return _finish(content["subject"], blocks, token, "reminders",
                   "You're getting this because you have a PI Coach account.")


def render_broadcast(subject: str, body: str, token: str) -> dict:
    """An announcement written on /admin. Plain text: blank lines separate paragraphs."""
    paragraphs = [" ".join(p.split("\n")).strip() for p in body.replace("\r\n", "\n").split("\n\n") if p.strip()]
    blocks: list[list[str]] = [[p] for p in paragraphs] + [[f"Open PI Coach: {link('/practice', 'features')}"]]
    return _finish(_one_line(subject, 150), blocks, token, "features",
                   "You're getting this because you asked to hear about new PI Coach features.")
