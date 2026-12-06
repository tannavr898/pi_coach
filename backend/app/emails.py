"""Email wording and layout (pure): a decision from reminders.py in, subject,
HTML and plain text out. Anything a person typed (names, chapter titles, an
announcement body) is escaped here."""

from __future__ import annotations

from html import escape

from . import config

_PRIMARY = "#1d4ed8"


def link(path: str, campaign: str) -> str:
    return f"{config.SITE_URL}{path}?utm_source=email&utm_campaign={campaign}"


def preferences_url(token: str, off: str = "") -> str:
    return f"{config.SITE_URL}/email-preferences?t={token}" + (f"&off={off}" if off else "")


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


def _message(subject: str, heading: str, paragraphs: list[str], button: tuple[str, str],
             items: list[str] | None = None, after: list[str] | None = None) -> dict:
    return {"subject": subject, "heading": heading, "paragraphs": paragraphs, "items": items or [],
            "after": after or [], "button": button}


def _intro(data: dict) -> dict:
    return _message(
        "Practice reminders are coming to PI Coach", "Reminders are coming",
        ["In a few days we'll start sending short reminders to help you keep practicing: today's study plan "
         "tasks, a weekly recap, chapter assignments, and a note if you've been away.",
         "You'll never get more than one a day. You can choose how often, or turn them off, before they start."],
        ("Choose how often", "/account"))


def _study(data: dict) -> dict:
    tasks = data.get("tasks") or []
    paragraphs = [_countdown(data)]
    if data.get("missed_yesterday"):
        paragraphs.append("Some of yesterday's list is still open. Your plan has worked it back in, "
                          "so just start with today.")
    paragraphs.append("Here is what's on your plan today:")
    items = [f"{_one_line(t.get('title'))} ({t.get('minutes', 0)} min)" for t in tasks[:6]]
    return _message(f"Today's plan: {_plural(len(tasks), 'task')}", "Today's practice", paragraphs,
                    ("Open my plan", "/study"), items)


def _review(data: dict) -> dict:
    n = data.get("reviews_due", 0)
    return _message(
        f"{_plural(n, 'term')} ready for review", "Time for a quick review",
        [f"{_plural(n, 'term')} you learned {'is' if n == 1 else 'are'} due for another look. "
         "Reviewing now is what makes it stick."],
        ("Review flashcards", "/study"))


def _plan_nudge(data: dict) -> dict:
    return _message(
        "Get a study plan for your competition", "Know what to do each day",
        ["Pick your event, your competition date and how much time you have. PI Coach lays out flashcards, "
         "quizzes and role-plays day by day, and reshuffles if you miss one."],
        ("Make a study plan", "/study"))


def _recap(data: dict) -> dict:
    counts = (("roleplays", "role-play", None), ("quizzes", "quiz", "quizzes"),
              ("blitzes", "Blitz round", None), ("flashcards", "flashcard", None))
    done = [_plural(data[key], one, many) for key, one, many in counts if data.get(key)]
    after = []
    if data.get("weak"):
        after.append("Worth working on next: " + ", ".join(_one_line(w, 60) for w in data["weak"][:3]) + ".")
    after.append(_countdown(data.get("plan") or {}))
    return _message("Your week on PI Coach", "Your week", ["In the last seven days you finished:"],
                    ("Keep going", "/study"), done, after)


def _winback(data: dict) -> dict:
    stage, untried = data.get("stage"), data.get("untried") or []
    if stage == 3:
        text, label, path = _tool(untried, (), _FLASHCARDS)
        heading = "Pick up where you left off"
        paragraphs = [text, "Five minutes is enough to keep what you've learned fresh."]
    elif stage == 7:
        text, label, path = _tool(untried, ("plan", "diagnostic", "blitz", "quiz", "roleplay"), _FLASHCARDS)
        heading = "Something that might help this week"
        paragraphs = ["It's been about a week.", text]
    elif stage == 14:
        text, label, path = _tool(untried, ("roleplay", "blitz", "quiz", "diagnostic"), _TOOLS["roleplay"])
        heading = "One rep to get back into it"
        paragraphs = ["It's been two weeks. You don't need to catch up on anything.", text]
    else:
        label, path = "Come back to practice", "/practice"
        heading = "We'll stop here for now"
        paragraphs = ["It's been about a month, so this is our last reminder until you're back.",
                      "Your progress is saved whenever you want it."]
    return _message(heading, heading, paragraphs, (label, path))


def _chapter(section: dict) -> dict:
    """A chapter email on its own: the section under it is the whole message."""
    if section.get("due"):
        subject = "A chapter assignment is due soon"
    elif section.get("overdue"):
        subject = "A chapter assignment is past due"
    elif section.get("new"):
        subject = "New from your chapter"
    else:
        subject = "You have a new chapter message"
    return _message(subject, subject, [], ("Open my chapter", "/chapter"))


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


def _layout(heading: str, blocks: list[tuple], footer: list[tuple[str, str]], note: str) -> tuple[str, str]:
    """(html, text) from blocks: ("p", str) | ("h", str) | ("list", [str]) | ("button", label, url)."""
    html = [f'<h1 style="font-size:20px;margin:0 0 16px">{escape(heading)}</h1>']
    text = [heading, ""]
    for kind, *value in blocks:
        if kind == "p":
            html.append(f'<p style="margin:0 0 14px">{escape(value[0])}</p>')
            text += [value[0], ""]
        elif kind == "h":
            html.append(f'<h2 style="font-size:16px;margin:20px 0 8px">{escape(value[0])}</h2>')
            text.append(value[0])
        elif kind == "list":
            rows = "".join(f'<li style="margin:0 0 6px">{escape(v)}</li>' for v in value[0])
            html.append(f'<ul style="margin:0 0 14px;padding-left:20px">{rows}</ul>')
            text += [f"- {v}" for v in value[0]] + [""]
        else:
            label, url = value
            html.append(f'<p style="margin:20px 0"><a href="{escape(url)}" style="background:{_PRIMARY};'
                        'color:#ffffff;text-decoration:none;padding:11px 18px;border-radius:8px;'
                        f'display:inline-block">{escape(label)}</a></p>')
            text += [f"{label}: {url}", ""]
    links = " &nbsp;|&nbsp; ".join(f'<a href="{escape(url)}" style="color:#475569">{escape(label)}</a>'
                                   for label, url in footer)
    address = f"<br>{escape(config.MAILING_ADDRESS)}" if config.MAILING_ADDRESS else ""
    body = ('<!doctype html><html><body style="margin:0;background:#f8fafc;color:#0f172a;'
            'font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.55">'
            '<div style="max-width:520px;margin:0 auto;padding:28px 20px">'
            '<p style="margin:0 0 20px;font-weight:bold">PI Coach</p>'
            f'{"".join(html)}'
            '<p style="margin:28px 0 0;border-top:1px solid #e2e8f0;padding-top:14px;font-size:12px;color:#475569">'
            f"{escape(note)}<br>{links}{address}</p></div></body></html>")
    text += ["--", note] + [f"{label}: {url}" for label, url in footer]
    if config.MAILING_ADDRESS:
        text.append(config.MAILING_ADDRESS)
    return body, "\n".join(text)


def _finish(subject: str, heading: str, blocks: list[tuple], token: str, which: str, note: str) -> dict:
    footer = [("Email settings", preferences_url(token)), ("Unsubscribe", preferences_url(token, which))]
    html, text = _layout(heading, blocks, footer, note)
    return {"subject": subject, "html": html, "text": text, "unsubscribe": one_click_url(token, which)}


def render_reminder(email: dict, first_name: str, token: str) -> dict:
    kind, section = email["kind"], email.get("chapter")
    content = _BUILDERS[kind](email.get("data") or {}) if kind in _BUILDERS else _chapter(section or {})
    name = _one_line(first_name, 40)
    blocks: list[tuple] = [("p", f"Hi {name}," if name else "Hi,")]
    blocks += [("p", p) for p in content["paragraphs"] if p]
    if content["items"]:
        blocks.append(("list", content["items"]))
    blocks += [("p", p) for p in content["after"] if p]
    lines = _chapter_lines(section)
    if lines:
        if kind != "chapter":
            blocks.append(("h", "From your chapter"))
        blocks.append(("list", lines))
    label, path = content["button"]
    # The introduction's button must work signed out: it is how someone says no.
    blocks.append(("button", label, preferences_url(token) if kind == "intro" else link(path, kind)))
    if lines and kind != "chapter":
        blocks.append(("p", f"Your chapter: {link('/chapter', kind)}"))
    return _finish(content["subject"], content["heading"], blocks, token, "reminders",
                   "You're getting this because you have a PI Coach account with reminders on.")


def render_broadcast(subject: str, body: str, token: str) -> dict:
    """An announcement written on /admin. Plain text: blank lines separate paragraphs."""
    paragraphs = [p.strip() for p in body.replace("\r\n", "\n").split("\n\n") if p.strip()]
    blocks: list[tuple] = [("p", " ".join(p.split("\n"))) for p in paragraphs]
    blocks.append(("button", "Open PI Coach", link("/practice", "features")))
    title = _one_line(subject, 150)
    return _finish(title, title, blocks, token, "features",
                   "You're getting this because you asked to hear about new PI Coach features.")
