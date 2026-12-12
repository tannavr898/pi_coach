"""Structural guards for the study corpus.

Cheap checks that catch the things that would embarrass us fastest (a stray
PI-style code, a corrupted term, a graded criterion with no study card)."""

from __future__ import annotations

import re

from app import framework, terms

# A PI-style code, e.g. "CRM:001" / "MK:LAW:007". Our ids never look like this.
_PI_CODE = re.compile(r"\b[A-Z]{2,4}:\d{3}\b")


# --- always-on structural guards -------------------------------------------


def test_framework_and_corpus_agree():
    """Every graded criterion has a study term, and every term's criterion resolves."""
    crit_ids = {c["id"] for c in framework.all_criteria()}
    linked = {t["criterion_id"] for t in terms.all_terms() if t.get("criterion_id")}
    assert linked <= crit_ids, f"terms point at criteria that don't exist: {linked - crit_ids}"
    assert crit_ids <= linked, f"graded criteria with no study term: {crit_ids - linked}"


def test_terms_are_well_formed():
    all_terms = terms.all_terms()
    ids = [t["id"] for t in all_terms]
    assert len(ids) == len(set(ids)), "duplicate term ids"
    for t in all_terms:
        assert t["tier"] in ("core", "extended"), f"{t['id']}: bad tier {t['tier']!r}"
        # core means "we grade this", the tier and the link must not drift apart.
        assert (t["tier"] == "core") == bool(t.get("criterion_id")), (
            f"{t['id']}: tier={t['tier']} but criterion_id={t.get('criterion_id')!r}"
        )
        assert t["name"] and t["definition"], f"{t['id']}: missing name/definition"
        assert t["example"] and all(t["example"][b] for b in terms.BEATS), f"{t['id']}: incomplete beats"
        assert t["mistake"], f"{t['id']}: missing mistake"


def test_no_pi_codes_anywhere_in_the_corpus():
    """No DECA-style PI code leaked into a term's text or id."""
    for t in terms.all_terms():
        blob = " ".join(str(v) for v in t.values() if isinstance(v, str))
        assert not _PI_CODE.search(blob), f"{t['id']}: PI-style code in text"
        assert t["id"].startswith(("FW-", "T-")), f"{t['id']}: unexpected id scheme"


def test_definitions_are_student_facing_not_grading_questions():
    """A term's definition teaches; a criterion's definition is a grading question.
    Keeping them distinct is a deliberate anti-PI structural choice (framework-notes)."""
    for t in terms.all_terms():
        assert not t["definition"].lower().startswith("does the "), f"{t['id']}: grading question on a card"


def test_no_dashes_in_anything_a_student_reads():
    """House style: no em/en dashes in shipped copy. Regenerating cards is the way
    this regresses, so gen_terms.py's prompt bans them and this catches a slip."""
    bad = []
    for t in terms.all_terms():
        for k, v in t.items():
            vals = v.values() if isinstance(v, dict) else ([v] if isinstance(v, str) else [])
            for s in vals:
                if "\u2014" in s or "\u2013" in s:
                    bad.append(f"{t['id']}.{k}")
    for c in framework.all_criteria():
        for k, v in c.items():
            if isinstance(v, str) and ("\u2014" in v or "\u2013" in v):
                bad.append(f"{c['id']}.{k}")
    assert not bad, f"em/en dashes in student-facing copy: {bad[:10]}"
