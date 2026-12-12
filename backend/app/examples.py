"""Few-shot examples for live scenario generation, drawn from our own hand-written bank.

They calibrate length, structure and tone of what the model writes. They are never
returned as the new role-play: the prompt tells the model to invent a new company,
people and problem.
"""

from __future__ import annotations

import random

from . import events, pis, scenario_bank


def _shaped(banked: dict) -> dict:
    """A bank entry as the {pis, situation, judge_questions} shape the prompt expects."""
    return {
        "pis": [c["name"] for c in pis.get_pis(banked["pi_ids"])],
        "situation": banked["situation"],
        "judge_questions": banked["followup_questions"],
        "cluster": (events.get_event(banked["event"]) or {}).get("cluster", ""),
    }


def pick(event: dict, count: int = 1) -> list[dict]:
    """Bank role-plays of the right format for this event (principles vs series),
    preferring ones from the same career cluster."""
    principles = event.get("kind") == "principles"
    pool = []
    for s in scenario_bank._all():
        ev = events.get_event(s["event"]) or {}
        if (ev.get("kind") == "principles") == principles:
            pool.append(s)
    same = [s for s in pool if (events.get_event(s["event"]) or {}).get("cluster") == event.get("cluster")]
    random.shuffle(same)
    random.shuffle(pool)
    out: list[dict] = []
    for s in same + pool:
        if s not in out:
            out.append(s)
        if len(out) >= count:
            break
    return [_shaped(s) for s in out]


def words_for(event: dict, level: str) -> str:
    """Target length of the participant-facing situation (principles about 190-260
    words, series about 330-500, team events a little longer)."""
    kind = event.get("kind", "individual")
    if kind == "principles":
        return "190-260 words"
    base = {"district": (330, 400), "state": (380, 450), "icdc": (420, 500)}.get(level, (330, 400))
    if kind == "team":
        base = (base[0] + 60, base[1] + 70)
    return f"{base[0]}-{base[1]} words"
