"""Request/response models for the content loop (independent framework)."""

from __future__ import annotations

import datetime as _dt
from typing import Literal

from pydantic import BaseModel, Field

Level = Literal["district", "state", "icdc"]
Mode = Literal["learn", "competition"]
RubricLevel = Literal["novice", "developing", "proficient", "exemplary"]


# --- shared ---------------------------------------------------------------


class FlashcardExample(BaseModel):
    """A term-specific worked example, run through the four DECA beats (the Tips-page
    method), used as the back of a flashcard."""
    define: str = ""
    explain: str = ""
    connect: str = ""
    above: str = ""


class Criterion(BaseModel):
    """One evaluation criterion, as shown to the participant on the cover sheet.

    This is what the app GRADES (framework.json). Study content lives on Term.

    In Competition mode the teaching fields (definition / strong_looks_like /
    weak_looks_like) are blanked server-side so the participant sees only the
    names, the criteria are still graded by id from the framework. In Learn mode
    they are populated so the UI can teach what "good" looks like.
    """

    id: str
    domain: str = ""
    topic: str = ""
    name: str
    # A grading QUESTION ("does the response…"), not a student-facing definition,
    # a deliberate structural choice; see data/framework-notes.md.
    definition: str = ""
    strong_looks_like: str = ""
    weak_looks_like: str = ""
    coaches: str = ""


class Term(BaseModel):
    """One study term, the unit of flashcard and course content (terms.json).

    A term is what a student STUDIES; a Criterion is what the app GRADES. They were
    the same object while the corpus matched the framework 1-to-1; splitting them is
    what lets the library grow past the 282 graded criteria without touching grading.

    `criterion_id` is set when the term maps to a graded framework criterion, that
    join drives weak-term highlighting, the Section 2 depth award, and the core tier.
    Study-only terms have `criterion_id=None` and are never graded directly.
    """

    id: str
    criterion_id: str | None = None
    tier: Literal["core", "extended"] = "extended"
    domain_id: str = ""
    domain: str = ""
    topic: str = ""
    name: str
    coaches: str = ""
    # The plain, student-facing definition. Distinct from a Criterion.definition,
    # which is a grading question ("does the response…") and never shown on a card.
    definition: str = ""
    example: FlashcardExample | None = None
    mistake: str = ""


class DomainSummary(BaseModel):
    id: str
    name: str
    blurb: str = ""
    criteria_count: int = 0


class EventSummary(BaseModel):
    """One role-play event in the picker (our own catalog, events.json)."""

    id: str
    name: str
    cluster: str = ""
    kind: str = ""  # principles | individual | team
    quantitative: bool = False  # math-heavy events get deterministic math checks
    blurb: str = ""
    # Original example prompts that pre-fill the "what to focus on" box.
    suggestions: list[str] = []
    # Scope hints for the Knowledge Check: the domains this event draws on, the
    # written exam it sits, and the union that exam covers. The exam is not the
    # cluster: every Principles event sits Business Administration Core.
    domain_ids: list[str] = []
    exam: str = ""
    exam_domain_ids: list[str] = []


class Timing(BaseModel):
    """Presentation clock for a role-play (seconds). Team events get more time."""

    prep_seconds: int = 600
    present_seconds: int = 600
    target_seconds: int = 450  # recommended *speaking* time (delivery is graded on this)


class PublicConfig(BaseModel):
    """Client-safe runtime config served to the SPA (no secrets)."""

    posthog_key: str = ""
    posthog_host: str = "https://us.i.posthog.com"
    # Supabase URL + anon key are public (the anon key is safe client-side; row
    # access is enforced by RLS + the backend). Empty = login disabled in the UI.
    supabase_url: str = ""
    supabase_anon_key: str = ""


class FeedbackRequest(BaseModel):
    """A piece of user feedback (no account required)."""

    message: str = Field(min_length=1, max_length=4000)
    rating: int | None = Field(default=None, ge=1, le=5)
    email: str = Field(default="", max_length=200)
    page: str = Field(default="", max_length=80)


# --- POST /api/scenario ---------------------------------------------------


class ScenarioRequest(BaseModel):
    # The event the student is practicing for (id from events.json). Drives which
    # framework domains feed generation. Optional so the plain free-text path
    # still works, but the UI always sends one.
    event: str = Field(default="", max_length=80)
    # Optional free-text focus ("a promotion that isn't converting"). If empty, we
    # generate a random scenario within the event's scope.
    request: str = Field(default="", max_length=400)
    level: Level = "district"
    mode: Mode = "competition"
    # Recent scenario-variety combo signatures for THIS user+event (newest last),
    # so the backend can skip immediate repeats when sampling the taxonomy. Client
    # tracks these locally; empty on the free-text / no-taxonomy paths. Capped to
    # keep the payload small.
    avoid: list[str] = Field(default_factory=list, max_length=20)
    # Cached-scenario ids this browser has already been served, so the cache never
    # hands the same role-play to the same person twice. Signed-in users also get
    # their history joined server-side (which survives a new device); this list is
    # what makes the guarantee hold for anonymous visitors too. Capped so a stale
    # or hostile client can't post an unbounded payload.
    seen: list[str] = Field(default_factory=list, max_length=200)


class Sampling(BaseModel):
    """The scenario-variety combination the backend sampled and injected (Phase 3).
    Returned so the client can remember it (avoid immediate repeats) and the admin
    QA page can see what drove the scenario. Absent when no taxonomy was applied."""
    signature: str
    labels: dict[str, str] = {}


class Bullet(BaseModel):
    """One official-sheet line: a named item and its wording (a Solution element or a
    Career Competency)."""
    name: str
    text: str


class ScenarioResponse(BaseModel):
    # True when this role-play was built on the event's real DECA performance
    # indicators and carries the official sheet sections below. False for events with
    # no official list on file, which keep the framework criteria.
    official: bool = False
    cluster: str = ""
    instructional_area: str = ""
    solution: list[Bullet] = []
    competencies: list[Bullet] = []
    judge_role: str = ""
    # What we understood from the request.
    topic: str
    industry: str = ""
    # The event this was generated for (display name), if one was chosen.
    event: str = ""
    event_kind: str = ""  # principles | individual | team
    quantitative: bool = False  # calculations will be math-checked
    team: bool = False  # two-person event: enables speaker diarization
    timing: Timing = Field(default_factory=Timing)
    domain_focus: list[str] = []
    level: Level
    mode: Mode
    # The criteria this role-play is generated against AND will be scored against.
    # (Teaching fields are populated only in Learn mode.)
    criteria: list[Criterion]
    procedures: list[str]
    # Participant-facing situation ONLY, never the judge instructions.
    situation: str
    # A one-sentence challenge framing of the situation, used as the headline on the
    # shareable results card. Empty is normal and non-fatal: scenarios pooled before
    # this field existed have no hook, and the client falls back to `topic`.
    hook: str = ""
    # The judge's set follow-up questions, surfaced to the participant only AFTER
    # they submit their main response (mirrors a real role-play), then graded.
    followup_questions: list[str]
    # The variety combination that shaped this scenario (Phase 3), or null when the
    # event has no taxonomy yet / a free-text focus was used.
    sampling: Sampling | None = None
    # The shared-pool id of this scenario, when it came from (or was added to) the
    # scenario cache. The client records it so it is never served the same
    # role-play twice. Null when caching is disabled (no Supabase configured).
    scenario_id: str | None = None


# --- POST /api/score-content ----------------------------------------------


class ScoreRequest(BaseModel):
    scenario: str = Field(description="The situation the participant responded to.")
    criteria_ids: list[str] = Field(min_length=1)
    response: str = Field(min_length=1)
    followup_questions: list[str] = []
    followup_answer: str = ""
    # The event id, so scoring can re-derive (server-side) whether this is a
    # quantitative event and should run deterministic math verification.
    event: str = ""
    # Delivery signal for Section 3 (Professional Presentation). When the response
    # was spoken, the client forwards the deterministic delivery score (0-100) so
    # the presentation section can blend objective pace/filler/pause metrics with
    # the model's read of conversational delivery + follow-up quality. Typed runs
    # leave these unset and Section 3 rests on the written answer + follow-up.
    spoken: bool = False
    delivery_score: int | None = Field(default=None, ge=0, le=100)


class MathCheck(BaseModel):
    """One calculation, recomputed deterministically by the backend. `computed`
    is authoritative; `claimed` is what the student's response asserted (if any)."""

    label: str = ""
    expression: str = ""
    unit: str = ""
    claimed: float | None = None
    computed: float | None = None
    ok: bool | None = None  # True/False when comparable, None when nothing to compare
    note: str = ""


class CriterionScore(BaseModel):
    criterion_id: str
    name: str
    domain: str = ""
    topic: str = ""
    level: RubricLevel
    points: int
    max_points: int
    # One-line headline (shown collapsed); feedback is the full detail (expandable).
    headline: str = ""
    feedback: str = ""
    # Verbatim quotes from the participant's response/follow-up, for highlighting.
    evidence: list[str] = []
    # Concrete things that were missing/too weak and would raise the level. These
    # are ABSENT from the response, so they can't be highlighted, listed instead.
    gaps: list[str] = []
    # An example of a stronger line the participant could have said for this
    # criterion, surfaced inline in the transcript as "what you could have said".
    suggestion: str = ""


# --- Section 2: Analytical & Problem-Solving --------------------------------


class SubScore(BaseModel):
    """One 1-4 analytical sub-criterion (framing / solution quality / PI
    application) with the phrase that justifies it."""

    score: int  # 1-4
    justification: str = ""
    evidence: str | None = None


class CreativityScore(BaseModel):
    """Bonus-only creativity award for Section 2 (0, +0.25, or +0.5). Never a
    penalty, a plain, correct answer earns 0 here and loses nothing."""

    bonus: float = 0.0
    justification: str = ""
    evidence: str | None = None


class DepthScore(BaseModel):
    """Bonus-only depth award for Section 2 (0, +0.25, +0.5), the same rail as
    CreativityScore, and never a penalty.

    Rewards a competitor who brings in a RELEVANT business term the scenario didn't
    require and genuinely uses it. Deliberately parked in Section 2 (application),
    never Section 1: Section 1's strong/weak bar is the app's anti-inflation
    mechanism, and paying out there for vocabulary would undo the one thing the
    grader is strictest about.

    The bonus is zeroed unless the model cites a verbatim quote that we can find in
    the participant's own text (main.py checks). So "we should segment the market",
    said and dropped, earns nothing, mention is not application.
    """

    bonus: float = 0.0
    # Study-term ids the model judged genuinely applied. Feeds study progress as
    # roleplay-grade evidence, the strongest kind.
    terms: list[str] = []
    justification: str = ""
    evidence: str | None = None


class AnalyticalSection(BaseModel):
    """Section 2, how well the competitor APPLIES business thinking to solve the
    scenario. Sub-scores come from the model; the roll-up arithmetic is computed
    deterministically by the backend (never trusted to the model)."""

    weight: float = 0.25
    framing: SubScore
    solution_quality: SubScore
    pi_application: SubScore
    creativity: CreativityScore
    # Default so sessions stored before the depth award still parse.
    depth: DepthScore = Field(default_factory=DepthScore)
    core_score: float = 0.0  # (2a×0.30)+(2b×0.45)+(2c×0.25)
    section_score: float = 0.0  # min(4, core + creativity + depth)
    section_percent: float = 0.0  # section_score / 4 × 100


# --- Section 3: Career Competencies ------------------------------------------


class CareerCompetenciesSection(BaseModel):
    """Section 3, four competencies each scored 1-4 by the model; the section
    score is their plain average, computed by the backend."""

    weight: float = 0.10
    critical_thinking: SubScore
    communication: SubScore
    decision_making: SubScore
    innovation: SubScore
    section_score: float = 0.0  # mean of the four, 1-4
    section_percent: float = 0.0  # section_score / 4 × 100


# --- Section 4: Presentation Technique ---------------------------------------


class PresentationSection(BaseModel):
    """Section 3, delivery + follow-up handling, rolled to a single 0-4 score.
    When the run was spoken, section_percent blends the deterministic delivery
    score with the model's read; typed runs use the model's read alone."""

    weight: float = 0.15
    section_score: float = 0.0  # 0-4
    section_percent: float = 0.0
    notes: str = ""


# --- Final weighted result --------------------------------------------------


class FinalScore(BaseModel):
    """The weighted roll-up: 50% PIs + 25% analytical + 10% career competencies
    + 15% presentation."""

    percent: float = 0.0
    top_strength: str = ""
    biggest_weakness: str = ""
    one_key_fix: str = ""


class ScoreResponse(BaseModel):
    scores: list[CriterionScore]
    total_points: int
    max_points: int
    # Kept for existing UI/analytics: this is now the FINAL weighted percent
    # (rounded), so a single number still reads as "the score".
    overall_percent: int
    overall_level: RubricLevel
    summary: str = ""
    strengths: list[str] = []
    improvements: list[str] = []
    followup_feedback: str = ""
    # Deterministically recomputed calculations (quantitative events only).
    math_checks: list[MathCheck] = []
    # --- 4-section weighted rubric ---
    # Section 1 (Performance Indicators, 50%) rolls up from `scores`.
    pi_section_score: float = 0.0  # 0-4
    pi_section_percent: float = 0.0
    analytical: AnalyticalSection | None = None  # Section 2 (25%)
    # Optional so sessions stored before this section existed still parse.
    career_competencies: CareerCompetenciesSection | None = None  # Section 3 (10%)
    presentation: PresentationSection | None = None  # Section 4 (15%)
    final: FinalScore | None = None


# --- POST /api/score-delivery (voice) -------------------------------------


class FillerCount(BaseModel):
    word: str
    count: int


class CrutchCount(BaseModel):
    phrase: str
    count: int


class LongPause(BaseModel):
    at_seconds: float
    length_seconds: float


class DeliveryComponent(BaseModel):
    label: str
    score: int
    hint: str = ""
    # True for components that are shown but weighted lightly (currently only the
    # video eye-contact check, which is sampled rather than measured over the whole
    # rep). The UI marks these so a student can tell which numbers carry weight.
    advisory: bool = False


class SpeakerStat(BaseModel):
    """Per-speaker delivery breakdown for team events (from diarization)."""

    speaker: str  # "A", "B", …
    talk_seconds: float
    talk_share: float  # 0..1 fraction of total speaking time
    word_count: int
    filler_count: int
    pace_wpm: int


class Utterance(BaseModel):
    """One continuous turn by a single speaker (team transcript view)."""

    speaker: str
    text: str
    start_seconds: float
    end_seconds: float


class DeliveryMetrics(BaseModel):
    duration_seconds: float
    word_count: int
    pace_wpm: int
    pace_flag: Literal["slow", "good", "fast"]
    filler_count: int
    filler_per_min: float
    fillers: list[FillerCount] = []
    crutch_phrases: list[CrutchCount] = []
    pause_count: int
    long_pauses: list[LongPause] = []
    longest_pause_seconds: float
    time_used_seconds: float
    time_target_seconds: int
    time_flag: Literal["short", "good", "long"]
    reading_signal: bool
    notes: list[str] = []
    # Deterministic 0-100 delivery score + its component breakdown. Blended into
    # the overall score when the participant spoke.
    delivery_score: int = 0
    delivery_components: list[DeliveryComponent] = []
    # Team events only: who spoke how much, and a plain-language balance note.
    speakers: list[SpeakerStat] = []
    dominated_by: str = ""  # speaker label if one voice dominated, else ""
    balance_note: str = ""


class DeliveryResponse(BaseModel):
    transcript: str
    metrics: DeliveryMetrics
    # Team events only: the transcript split into speaker turns.
    utterances: list[Utterance] = []


# --- Account / progress (logged-in users) ----------------------------------

class SessionSaveRequest(BaseModel):
    """A completed session to persist (the feedback-screen bundle). The backend
    flattens a few columns from these for cheap progress queries."""

    scenario: ScenarioResponse
    score: ScoreResponse
    response: str
    followup_answer: str = ""
    delivery: DeliveryMetrics | None = None
    # Observable video counts, when the student opted into video for this rep.
    # Counts and notes only, no frames, ever.
    video: VideoMetrics | None = None
    utterances: list[Utterance] = []
    event_id: str = ""  # stable event slug (for grouping / targeted practice)
    retry_of_session_id: str | None = None


class SessionSaved(BaseModel):
    id: str


class SessionSummary(BaseModel):
    """Compact row for the recent-sessions list."""

    id: str
    created_at: str
    topic: str = ""
    event: str = ""
    content_score: int = 0
    level: RubricLevel = "novice"
    mode: str = ""
    filler_per_min: float | None = None
    pace_wpm: int | None = None
    retry_of_session_id: str | None = None


class SessionDetail(BaseModel):
    """A full stored session, enough to re-render the feedback screen."""

    id: str
    created_at: str
    scenario: ScenarioResponse
    score: ScoreResponse
    response: str
    followup_answer: str = ""
    delivery: DeliveryMetrics | None = None
    # Observable video counts, when the student opted into video for this rep.
    # Counts and notes only, no frames, ever.
    video: VideoMetrics | None = None
    utterances: list[Utterance] = []
    retry_of_session_id: str | None = None


class DeliveryTrend(BaseModel):
    available: bool
    note: str
    metric: str = "filler_per_min"
    early: float | None = None
    recent: float | None = None
    recent_wpm: int | None = None
    spoken_sessions: int = 0


class CriterionMastery(BaseModel):
    criterion_id: str
    name: str
    domain: str = ""
    sessions: int
    recent_level: RubricLevel
    consistent_level: RubricLevel
    avg_rank: float


class WeakestCriterion(BaseModel):
    criterion_id: str
    name: str
    domain: str = ""
    consistent_level: RubricLevel
    note: str


class ScoreTrendPoint(BaseModel):
    created_at: str
    score: int


class ScoreTrend(BaseModel):
    available: bool
    points: list[ScoreTrendPoint] = []
    direction: str = "flat"
    note: str


class ProgressResponse(BaseModel):
    sessions_count: int
    delivery_trend: DeliveryTrend
    criterion_mastery: list[CriterionMastery] = []
    weakest_criterion: WeakestCriterion | None = None
    score_trend: ScoreTrend


# --- Study courses --------------------------------------------------------


class CourseUnit(BaseModel):
    """One topic's worth of terms, the chunk a student finishes in a sitting.

    Progress fields are zero for anonymous visitors: the path renders for anyone,
    it just doesn't remember them.
    """

    id: str
    domain_id: str = ""
    domain: str = ""
    topic: str = ""
    core_ids: list[str] = []
    extended_ids: list[str] = []
    known: int = 0
    learning: int = 0
    total: int = 0
    # Core counted separately: the UI shows one tier at a time, and on the Core path
    # a unit's progress has to be out of its core terms to ever reach 100%.
    core_known: int = 0
    core_learning: int = 0
    core_total: int = 0
    done: bool = False


class CourseResponse(BaseModel):
    """An event's full study path, newest progress folded in."""

    event_id: str
    event: str
    cluster: str = ""
    exam: str = ""   # the written exam this event sits (see courses.py)
    units: list[CourseUnit] = []
    core_count: int = 0
    extended_count: int = 0
    total: int = 0
    known_count: int = 0
    # Started but not proven. Lets the UI show that flipping cards did something
    # without letting flips complete the path (see study.py).
    learning_count: int = 0
    core_known: int = 0
    core_learning: int = 0
    # The Core path is the promise ("every skill we grade you on for this event"),
    # so it gets its own number instead of being averaged into the whole corpus.
    core_percent: int = 0
    percent: int = 0
    # Whether this is the event the user enrolled in (false when just browsing).
    enrolled: bool = False


class EnrollRequest(BaseModel):
    event_id: str = Field(min_length=1, max_length=80)


class StudyMark(BaseModel):
    """One study event to fold into a term's progress. `verdict` is required for
    quiz/blitz/roleplay evidence and ignored for a flip (seeing a card proves
    nothing). The ranking, and why a quiz can never finish a term, live in
    app/study.py."""

    term_id: str = Field(min_length=1, max_length=40)
    evidence: Literal["flip", "quiz", "blitz", "roleplay"] = "flip"
    verdict: Literal["correct", "partial", "missed", ""] = ""


class StudyMarkRequest(BaseModel):
    marks: list[StudyMark] = Field(min_length=1, max_length=60)


class StudyMarkResponse(BaseModel):
    updated: int = 0


class PublicStats(BaseModel):
    """Site-wide totals (app/stats.py). `visible` names the ones that have cleared
    their own threshold, in display order; `show` is whether any has."""

    roleplays: int = 0
    blitzes: int = 0
    scenarios: int = 0
    quizzes: int = 0
    questions: int = 0
    cards: int = 0
    visible: list[str] = []
    show: bool = False


class StatReport(BaseModel):
    """Study the browser did on its own, for the site-wide counters."""

    kind: Literal["quiz", "flashcards"]
    # Questions answered in the finished round, or cards turned over.
    count: int = Field(ge=1, le=1000)


# --- study plans --------------------------------------------------------------
# A plan is recomputed from these inputs on every load (see app/plan.py), so the
# inputs are the only thing a student ever sends.


class PlanStage(BaseModel):
    """One competition on the student's calendar (District, State, ICDC...)."""

    name: str = Field(default="Competition", max_length=40)
    date: _dt.date


class PlanInputs(BaseModel):
    event_id: str = Field(min_length=1, max_length=80)
    stages: list[PlanStage] = Field(min_length=1, max_length=5)
    # Minutes per weekday, Sunday first (JavaScript's getDay order). Bounds per
    # entry are checked in plan.validate_inputs so the message is readable.
    day_minutes: list[int] = Field(min_length=7, max_length=7)
    goal: Literal["core", "all"] = "core"


class PlanTask(BaseModel):
    id: str
    # "quiz" is a scheduled practice test: cluster-wide multiple choice, carrying
    # no term_ids because it deliberately reaches past the day's deck.
    # "live" is a role-play with a real person, the one self-reported task.
    # "retry" is a second try: terms the student set aside on an earlier day.
    kind: Literal["learn", "weak", "retry", "review", "roleplay", "mock", "quiz", "live"]
    title: str
    detail: str = ""
    minutes: int = 0
    term_ids: list[str] = []
    unit_id: str = ""
    criterion_name: str = ""
    tier: str = ""
    # Derived from progress, never self-reported. Zero for a preview.
    done: bool = False
    progress_done: int = 0
    progress_total: int = 0
    seen: int = 0
    # The task clock and set-aside state. `can_set_aside` is the server's call:
    # the clock ran out, or a term has been missed twice.
    spent_seconds: int = 0
    deferred_ids: list[str] = []
    reteach_ids: list[str] = []
    stuck_ids: list[str] = []
    time_up: bool = False
    can_set_aside: bool = False


class PlanDay(BaseModel):
    date: str
    weekday: int
    budget: int = 0
    planned: int = 0
    phase: str = ""   # learn | sharpen | taper | competition | done
    stage: str = ""   # the competition held this day, if any
    tasks: list[PlanTask] = []


class PlanWeek(BaseModel):
    start: str
    end: str
    phase: str = ""
    new_terms: int = 0
    retries: int = 0
    reviews: int = 0
    roleplays: int = 0
    live: int = 0
    minutes: int = 0
    stages: list[str] = []


class PlanStageOut(BaseModel):
    name: str
    date: str
    days_left: int
    past: bool = False


class PlanFeasibility(BaseModel):
    status: Literal["on_track", "tight", "behind", "done"]
    message: str = ""
    core_remaining: int = 0
    core_by_first_stage: int = 0
    core_finish_date: str | None = None
    needed_minutes_per_day: int | None = None
    full_finish_date: str | None = None


class PlanPhaseRun(BaseModel):
    """A contiguous phase, as day offsets from today (end exclusive)."""

    phase: str
    start_day: int
    end_day: int


class PlanCalendarDay(BaseModel):
    date: str
    kind: Literal["study", "competition"]
    minutes: int = 0
    summary: str = ""


class PlanHistoryDay(BaseModel):
    date: str
    planned: int = 0
    done: int = 0


class PlanTaskResult(BaseModel):
    term_id: str = Field(min_length=1, max_length=40)
    verdict: Literal["correct", "partial", "missed"]


class PlanTaskReport(BaseModel):
    """One study sitting on one of today's plan tasks."""
    task_id: str = Field(min_length=1, max_length=40)
    # Active seconds: the study screen open, visible and in use.
    seconds: int = Field(default=0, ge=0, le=3600)
    results: list[PlanTaskResult] = Field(default_factory=list, max_length=40)
    # "all": every unfinished term (needs the clock to have run out).
    # "stuck": only the terms missed twice.
    set_aside: Literal["", "all", "stuck"] = ""


class PlanResponse(BaseModel):
    event_id: str
    event: str
    goal: Literal["core", "all"] = "core"
    day_minutes: list[int] = []
    stages: list[PlanStageOut] = []
    feasibility: PlanFeasibility
    today: PlanDay
    days: list[PlanDay] = []
    weeks: list[PlanWeek] = []
    phases: list[PlanPhaseRun] = []
    calendar: list[PlanCalendarDay] = []
    history: list[PlanHistoryDay] = []
    # Role-plays with a real person: how many they've reported, and how many the
    # plan is aiming for before the first competition still ahead.
    live_done: int = 0
    live_target: int = 0
    # False for a signed-out preview (or an unsaved what-if).
    saved: bool = False


# --- Mastery Blitz (Phase 5) ----------------------------------------------


class BlitzScenario(BaseModel):
    """A short, predetermined drill scenario. `domain_id` and `topics` say which study
    terms it genuinely exercises, so a round can be matched to what is being drilled.
    A blank `domain_id` marks a generic scenario (the fallback)."""
    id: str
    text: str
    domain_id: str = ""
    topics: list[str] = []


class BlitzAnswer(BaseModel):
    """One drilled term + the student's quick (typed or transcribed) answer."""
    term_id: str
    response: str = ""


class BlitzScoreRequest(BaseModel):
    scenario: str = Field(max_length=1200)
    answers: list[BlitzAnswer] = Field(min_length=1, max_length=12)


class BlitzResult(BaseModel):
    term_id: str
    verdict: Literal["correct", "partial", "missed"] = "missed"
    note: str = ""


class BlitzScoreResponse(BaseModel):
    results: list[BlitzResult]


# --- GET /api/quiz ---------------------------------------------------------
# Pre-generated questions served straight off disk (app/quiz.py). The answer key
# travels with the question on purpose: the client grades the pick and shows the
# rationale instantly, with no model call and no token spend.


class QuizOption(BaseModel):
    """One answer choice. `rationale` is the teaching line shown after the pick:
    for a distractor it names the misconception behind it, for the right answer it
    says why it holds. Every option carries one, which is the rule that keeps
    distractors principled instead of filler."""

    id: str
    text: str
    correct: bool = False
    rationale: str = ""


class QuizQuestion(BaseModel):
    """One multiple-choice item. `term_ids` is the join back to the study corpus:
    it decides which deck a question belongs to and which terms a result marks.

    The generator's audit fields (difficulty justification, the icdc break test,
    review flags) stay in the bank file for review and are deliberately not served."""

    id: str
    level: Literal["district", "state", "icdc"] = "district"
    domain_id: str = ""
    domain: str = ""
    topic: str = ""
    term_ids: list[str] = []
    concepts: list[str] = []
    format: str = ""
    question: str
    options: list[QuizOption] = []


class QuizResponse(BaseModel):
    """A drawn set plus what the bank holds per level, so the UI can disable a tier
    that has not been generated instead of opening an empty quiz."""

    questions: list[QuizQuestion] = []
    counts: dict[str, int] = {}


class TranscribeResponse(BaseModel):
    transcript: str


# --- POST /api/score-video ------------------------------------------------


class VideoFrame(BaseModel):
    """One sampled still frame, extracted and downscaled in the browser.

    The full video is never recorded or uploaded, the client grabs stills from
    the live camera preview, so there is no video file at any point. These frames
    are held in memory for the length of the request and discarded."""

    media_type: str = Field(default="image/jpeg", max_length=32)
    # Base64 (no data: URI prefix). Frames are downscaled to ~512px before
    # encoding, which is all face/gaze/expression detection needs and is what
    # keeps the image-token cost down.
    data: str = Field(min_length=1)


class VideoRequest(BaseModel):
    # Capped at the server-side frame limit (app/video.py MAX_FRAMES). The client
    # widens its sampling interval to stay under this; the cap here is the
    # backstop, because it's the cap that protects the bill.
    frames: list[VideoFrame] = Field(default_factory=list, max_length=60)
    # The audio-only delivery score for this rep, if there was one. Sent so the
    # server can compute the (small, capped) video adjustment in one place rather
    # than trusting the client with grading arithmetic. Omitted on a typed rep,
    # where there is no delivery score to adjust.
    delivery_score: int | None = Field(default=None, ge=0, le=100)


class VideoMetrics(BaseModel):
    """Observable-only video results. Every field is a count of checks or a
    percentage derived from one, there is deliberately no confidence, charisma,
    engagement, or emotion score anywhere in this shape, because those cannot be
    observed from sampled frames and telling a nervous student they "seemed
    unconfident" is harmful feedback, not coaching."""

    checks: int = 0
    eye_contact_count: int = 0
    eye_contact_percent: float = 0.0
    positive_expression_count: int = 0
    positive_expression_percent: float = 0.0
    off_frame_count: int = 0
    off_frame_percent: float = 0.0
    # Plain coaching lines, computed deterministically from the counts above
    # (never model-authored), see app/video.py.
    notes: list[str] = []
    disclaimer: str = ""

    # How the sampled frames moved the delivery score. Signed, already capped and
    # scaled by sample size (see delivery.video_adjustment), 0.0 when there were
    # too few frames to say anything, which is the common case on a short rep.
    delivery_adjustment: float = 0.0
    adjusted_delivery_score: int | None = None
    # Plain-language explanation of the line above, always populated when video ran.
    # A score that moved without saying why is exactly the kind of unexplained
    # number this product refuses to show.
    adjustment_reason: str = ""
    # The advisory "Eye contact" row the Delivery tab appends to its components.
    delivery_component: DeliveryComponent | None = None


# --- chapters -----------------------------------------------------------------
# A school club: managers follow their students' practice, post to a feed,
# assign homework that completes itself from real activity, and message students.


class ProfileIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=40)
    last_name: str = Field(min_length=1, max_length=40)


class ProfileOut(BaseModel):
    first_name: str
    last_name: str


class ChapterInfo(BaseModel):
    id: str
    name: str
    school_name: str
    status: Literal["pending", "active", "rejected"]
    # Codes are only ever sent to the chapter's managers.
    join_code: str | None = None
    manager_code: str | None = None


class Membership(BaseModel):
    chapter: ChapterInfo
    role: Literal["manager", "student"]
    status: Literal["pending", "active"]
    unread_feed: int = 0
    unread_messages: int = 0


class MeResponse(BaseModel):
    profile: ProfileOut | None = None
    memberships: list[Membership] = []


class ChapterCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    school_name: str = Field(min_length=2, max_length=120)
    contact_email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ChapterJoin(BaseModel):
    code: str = Field(min_length=4, max_length=20)
    # The student saw, and accepted, what their managers will be able to see.
    consent: bool = False


class CodeRotate(BaseModel):
    which: Literal["join", "manager"]


class RosterStudent(BaseModel):
    user_id: str
    first_name: str = ""
    last_name: str = ""
    event_id: str = ""
    event: str = ""
    status: Literal["pending", "active"]
    requested_at: str = ""
    last_active: str | None = None
    roleplays_7d: int = 0
    study_runs_7d: int = 0
    avg_score_recent: int | None = None
    weakest: str = ""
    has_plan: bool = False
    # Share of planned tasks done over the last 7 scored days, when there is a plan.
    plan_follow_through: int | None = None


class RosterManager(BaseModel):
    user_id: str
    first_name: str = ""
    last_name: str = ""
    is_you: bool = False


class RosterResponse(BaseModel):
    chapter: ChapterInfo
    students: list[RosterStudent] = []
    managers: list[RosterManager] = []


class StudentProfile(BaseModel):
    """What a manager sees when they open a student: the same panels the student
    sees on their own Home, plus their study plan (read-only)."""

    user_id: str
    first_name: str = ""
    last_name: str = ""
    event_id: str = ""
    event: str = ""
    progress: ProgressResponse
    sessions: list[SessionSummary] = []
    course: CourseResponse | None = None
    plan: PlanResponse | None = None


AssignmentKind = Literal["roleplay", "quiz", "blitz", "flashcards"]


class AssignmentTarget(BaseModel):
    count: int = 1
    min_score: int | None = None   # roleplay
    min_pct: int | None = None     # quiz, blitz
    domain_id: str | None = None   # quiz, blitz, flashcards


class PostCreate(BaseModel):
    kind: Literal["announcement", "assignment"]
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(default="", max_length=4000)
    assignment_kind: AssignmentKind | None = None
    target: AssignmentTarget | None = None
    due_at: _dt.datetime | None = None
    # Empty = the whole chapter.
    audience: list[str] = Field(default=[], max_length=500)


class AssignmentStatus(BaseModel):
    done: int = 0
    count: int = 1
    status: Literal["done", "in_progress", "not_started", "overdue"]


class PostOut(BaseModel):
    id: str
    kind: Literal["announcement", "assignment"]
    title: str
    body: str = ""
    author_name: str = ""
    created_at: str
    assignment_kind: AssignmentKind | None = None
    target: AssignmentTarget | None = None
    domain: str = ""
    due_at: str | None = None
    audience_size: int | None = None
    # A student's own progress on it.
    mine: AssignmentStatus | None = None
    # Managers: how many assigned students have finished.
    done_count: int | None = None
    assigned_count: int | None = None


class AssignmentRow(BaseModel):
    user_id: str
    name: str
    status: AssignmentStatus


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    # Managers: who gets it. One id is a reminder; several sends each student
    # the same message in their own thread. Ignored for students.
    student_ids: list[str] = Field(default=[], max_length=500)


class MessageOut(BaseModel):
    id: str
    student_id: str
    sender_name: str = ""
    from_manager: bool
    mine: bool
    body: str
    created_at: str


class ThreadSummary(BaseModel):
    student_id: str
    name: str
    last_body: str = ""
    last_at: str | None = None
    unread: int = 0


class ReadMark(BaseModel):
    scope: str = Field(min_length=1, max_length=60)


class ActivityIn(BaseModel):
    # "live" is a role-play done with a real person: no terms, no score.
    kind: Literal["quiz", "blitz", "flashcards", "live"]
    term_ids: list[str] = Field(default=[], max_length=1000)
    score: int = Field(default=0, ge=0, le=1000)
    total: int = Field(default=0, ge=0, le=1000)


class AdminChapter(BaseModel):
    id: str
    name: str
    school_name: str
    contact_email: str
    status: str
    created_at: str
    creator_name: str = ""


class AdminChapterStatus(BaseModel):
    status: Literal["active", "rejected", "pending"]


# --- diagnostic ------------------------------------------------------------


class DiagnosticOption(BaseModel):
    """An option as served DURING the test: no key, no rationale. The answer key
    only comes back with the scored result, so the test measures instead of teaching."""

    id: str
    text: str


class DiagnosticQuestion(BaseModel):
    id: str
    domain_id: str = ""
    domain: str = ""
    topic: str = ""
    question: str
    options: list[DiagnosticOption] = []


class DiagnosticTest(BaseModel):
    event_id: str
    exam: str = ""
    level: Literal["district", "state", "icdc"] = "district"
    questions: list[DiagnosticQuestion] = []


class DiagnosticAnswer(BaseModel):
    question_id: str = Field(min_length=1, max_length=60)
    choice: str = Field(default="unsure", max_length=8)  # an option id, or "unsure"


class DiagnosticSubmit(BaseModel):
    event_id: str = Field(min_length=1, max_length=60)
    level: Literal["district", "state", "icdc"] = "district"
    answers: list[DiagnosticAnswer] = Field(min_length=1, max_length=60)


class DiagnosticDomain(BaseModel):
    domain_id: str
    name: str = ""
    asked: int = 0
    correct: int = 0
    wrong: int = 0
    unsure: int = 0
    band: Literal["mastered", "developing", "needs_work"] = "developing"
    pattern: str = ""  # gaps | misconceptions | mixed | ""
    term_ids: list[str] = []  # the cards behind the misses, for a one-tap practice deck
    change: float | None = None  # share-correct change since the previous attempt


class DiagnosticReviewOption(BaseModel):
    id: str
    text: str
    correct: bool = False
    rationale: str = ""


class DiagnosticReviewItem(BaseModel):
    question_id: str
    domain_id: str = ""
    topic: str = ""
    question: str
    outcome: Literal["correct", "wrong", "unsure"]
    choice: str = ""
    correct_id: str = ""
    options: list[DiagnosticReviewOption] = []
    term_ids: list[str] = []


class DiagnosticResult(BaseModel):
    event_id: str
    exam: str = ""
    level: Literal["district", "state", "icdc"] = "district"
    total: int = 0
    correct: int = 0
    unsure: int = 0
    domains: list[DiagnosticDomain] = []
    question_ids: list[str] = []
    created_at: str = ""
    saved: bool = False  # false for a signed-out visitor: the browser keeps it
    review: list[DiagnosticReviewItem] = []  # only on the fresh result, not the stored history
    previous: dict | None = None  # {created_at, correct, total} of the attempt this one is compared to


class DiagnosticHistory(BaseModel):
    latest: DiagnosticResult | None = None
    attempts: list[DiagnosticResult] = []  # newest first, without the review
