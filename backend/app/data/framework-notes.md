# PI Coach Evaluation Framework, author's notes

`framework.json` is PI Coach's own evaluation framework: the criteria the app grades
on for events that have no indicator list of their own (and the layer the study
corpus is linked to). It is stored as data so criteria can be edited and reviewed
without touching logic.

- **Authored from business fundamentals.** Every `name`, `definition` and quality bar
  is written in our own voice from general business knowledge.
- **Own structure and ids.** Ids are `FW-001` to `FW-282`, sequential in domain
  order. Selection and grouping run off `domain_id` and `topic`, so the ids carry no
  meaning and stay stable as the framework is edited.

A second layer, `pis.json`, holds the performance indicators that most events draw
from (see "Performance indicators" below). It is written in our own wording too.

## The domains (coverage)

Criteria are grouped under 13 standard business-field domains:

Business Law, Communication, Customer Relations, Economics, Emotional Intelligence,
Entrepreneurship, Financial Analysis, Human Resources, Marketing, Information
Management, Operations, Professional Development, Strategic Management.

Each domain is split into topics, and each topic holds several criteria. Domain
sizes range from 14 (Business Law) to 44 (Marketing), for **282 criteria** across
**119 topics**. Sizes track how much competency space each field covers.

### Why this density

Earlier drafts used about 57, then about 154 criteria. Both were too thin: a
role-play draws 4 to 6, and with too few criteria a student could memorize the
list. At 282 finer criteria a role-play surfaces real variety across sessions.

## The study corpus (terms.json)

`framework.json` is what we **grade**. `terms.json` is what a student **studies**.
Splitting them let the study library grow without touching scoring.

- **The framework stays at 282.** Scenario selection draws 4 to 6 from it and
  mastery math is tuned around it.
- **The corpus is 989 terms**: the 282 graded ones plus 707 study-only terms, each
  with a plain definition, a worked example through the four beats, and one common
  mistake.
- **`criterion_id`** links a term to its criterion when it has one. `tier` is
  **core** exactly when that link exists, so "core" means a skill we actually grade
  you on. A test pins that invariant (`tests/test_independence.py`).
- **Ids:** the original 282 keep their `FW-*` id; study-only terms are `T-*`.

Terms are generated offline by `scripts/gen_terms.py` from business fundamentals.

### The depth award (grading touches the corpus, carefully)

Section 2 offers the grader about 16 study terms adjacent to the criteria being
graded, and pays a **bonus-only** 0/+0.25/+0.5 for genuinely applying one. It is the
one place study content touches scoring, so three things constrain it:

1. It lives in **Section 2 (application), never Section 1**, whose strong/weak bar is
   the anti-inflation mechanism.
2. It is **capped** by the existing `min(4, ...)`, so vocabulary can never paper over
   weak analysis, and it is bonus-only: a plain correct answer loses nothing.
3. **Mention earns nothing.** The bonus is zeroed unless the model cites a quote we
   can find verbatim in the participant's own words (`main.py:_quoted`). That guard
   is code, not prompt wording.

## The grain (the most important design rule)

Criteria are authored at a **coachable, explainable grain**: each names one
identifiable skill a student can practice, sized so a student could explain it inside
a role-play's time. The grain test: *"Can a student read this and know specifically
what to work on?"* and *"Could they demonstrate it in the time they'd have?"*

- "Customer Relationship Thinking" (FW-025) passes (one coachable idea).
- "Marketing" is too broad; feedback would be useless.
- "Explain the birthday-offer tactic" is too narrow; a fragment.

Where a topic has real depth (Selling: prospecting, uncovering needs, handling
objections, closing), it gets several criteria so the coaching stays specific.

## The shape of each criterion

```json
{
  "id": "FW-025",
  "domain_id": "customer_relations",
  "domain": "Customer Relations",
  "topic": "Relationships",
  "name": "Customer Relationship Thinking",
  "definition": "<a coaching QUESTION, the bar the response must clear>",
  "strong_looks_like": "<what a strong answer demonstrates>",
  "weak_looks_like": "<what a weak answer looks like>",
  "coaches": "<the one skill this trains, in a phrase>"
}
```

- `definition` is written as a **question**, which frames the criterion as a coaching
  lens rather than a syllabus item.
- `strong_looks_like` / `weak_looks_like` are the **anti-inflation bar.** The grader
  scores against these, not against whether a keyword appeared, so a shallow answer
  that name-drops a concept is caught by the "weak" description.
- `definition` + `strong_looks_like` are what **Learn mode** shows the student before
  they attempt the role-play.

## Performance indicators (pis.json)

`pis.json` is the indicator layer: 2,170 short skill statements, each tagged with a
level (PQ, CS, SP, MN), an instructional area, a performance element, and the event
pools it belongs to (`event_tags`). The wording is our own: each indicator names one
skill in plain language.

- `app/pis.py` resolves an event and level to its eligible pool and shapes each
  indicator like a criterion, so scoring, caching and feedback code handles both the
  same way.
- The hand-written scenario bank picks indicators by id; live generation chooses from
  a candidate pool built by `pis.candidate_pool`.
- Events with no indicator list fall back to the framework criteria above.

## How the rest of the app uses these files

- **Interpretation and selection:** a free-text practice request is interpreted to a
  domain and an industry, then 4 to 6 relevant criteria (or indicators) are selected.
- **Generation:** the scenario generator is given the selected criteria and must write
  an original situation that genuinely requires each of them.
- **Scoring:** the grader references only the selected criteria, scores each against
  its `strong/weak_looks_like` bar, cites verbatim transcript evidence, and marks
  down shallow answers.

The criteria selected up front are the exact criteria scored against, so the scenario
always tests what it grades.
