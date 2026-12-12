// Typed client for the backend. The SPA only ever talks to /api/* (Vite proxies
// it to FastAPI in dev); keys live on the backend, never here. The judge's
// instructions never cross this boundary, only participant-facing content does.

export type Level = "district" | "state" | "icdc";
export type Mode = "learn" | "competition";

// What the app GRADES: one criterion on a scenario's cover sheet (/api/scenario).
export type Criterion = {
  id: string;
  domain: string;
  topic: string;
  name: string;
  // Teaching fields, populated in Learn mode, empty in Competition mode.
  definition: string;
  strong_looks_like: string;
  weak_looks_like: string;
  coaches: string;
};

// What a student STUDIES: one flashcard / course term (/api/terms). Distinct from
// Criterion, the study corpus is larger than the framework we grade against, so a
// term need not have a criterion at all. `criterion_id` is set on the graded ones
// (tier "core"), which is what weak-term highlighting keys off.
export type Term = {
  id: string;
  criterion_id: string | null;
  tier: "core" | "extended";
  domain_id: string;
  domain: string;
  topic: string;
  name: string;
  coaches: string;
  // The plain, student-facing definition (not Criterion's grading question).
  definition: string;
  example?: FlashcardExample | null;
  mistake?: string;
};

// A worked example run through the four DECA beats (the Tips-page method).
export type FlashcardExample = {
  define: string;
  explain: string;
  connect: string;
  above: string;
};

export type DomainSummary = {
  id: string;
  name: string;
  blurb: string;
  criteria_count: number;
};

export type EventKind = "principles" | "individual" | "team";

export type EventSummary = {
  id: string;
  name: string;
  cluster: string;
  kind: EventKind;
  quantitative: boolean;
  blurb: string;
  suggestions: string[];
  // The domains this event exercises, the written exam it sits, and the wider
  // union that exam covers. The exam is NOT the cluster: every Principles event
  // sits Business Administration Core whatever cluster its role-play is in.
  domain_ids: string[];
  exam: string;
  exam_domain_ids: string[];
};

export type Timing = {
  prep_seconds: number;
  present_seconds: number;
  target_seconds: number;
};

export type SheetItem = { name: string; text: string };

export type ScenarioResponse = {
  // True when built on the event's performance indicators; the fields
  // below then carry the sheet sections.
  pi_based?: boolean;
  cluster?: string;
  instructional_area?: string;
  solution?: SheetItem[];
  competencies?: SheetItem[];
  judge_role?: string;
  topic: string;
  industry: string;
  event: string;
  event_kind: string;
  quantitative: boolean;
  team: boolean;
  timing: Timing;
  domain_focus: string[];
  level: Level;
  mode: Mode;
  criteria: Criterion[];
  procedures: string[];
  situation: string;
  // One-sentence challenge framing of the situation, the headline on the shareable
  // results card. Optional: scenarios pooled before this field existed have none, so
  // the card falls back to `topic`.
  hook?: string;
  followup_questions: string[];
  // Phase 3: the scenario-variety combination the backend sampled + injected
  // (null when the event has no taxonomy yet or a free-text focus was used).
  sampling?: Sampling | null;
  // Shared-pool id when this scenario came from (or was added to) the scenario
  // cache. Recorded locally so we're never served the same role-play twice.
  scenario_id?: string | null;
};

// The variety combo that shaped a scenario. `signature` is an opaque id the client
// records to avoid immediate repeats; `labels` is for display/QA.
export type Sampling = {
  signature: string;
  labels: Record<string, string>;
};

export type RubricLevel = "novice" | "developing" | "proficient" | "exemplary";

export type CriterionScore = {
  criterion_id: string;
  name: string;
  domain: string;
  topic: string;
  level: RubricLevel;
  points: number;
  max_points: number;
  headline: string;
  feedback: string;
  evidence: string[];
  gaps: string[];
  suggestion: string;
};

export type MathCheck = {
  label: string;
  expression: string;
  unit: string;
  claimed: number | null;
  computed: number | null;
  ok: boolean | null;
  note: string;
};

// --- Section 2 (Analytical & Problem-Solving) ---
export type SubScore = {
  score: number; // 1-4
  justification: string;
  evidence: string | null;
};

export type CreativityScore = {
  bonus: number; // 0, 0.25, 0.5
  justification: string;
  evidence: string | null;
};

// Bonus-only credit for bringing in a related study term and actually applying it.
// `terms` are the study-term ids the grader credited, they feed study progress as
// the strongest evidence there is.
export type DepthScore = {
  bonus: number; // 0, 0.25, 0.5
  terms: string[];
  justification: string;
  evidence: string | null;
};

export type AnalyticalSection = {
  weight: number;
  framing: SubScore;
  solution_quality: SubScore;
  pi_application: SubScore;
  creativity: CreativityScore;
  depth: DepthScore;
  core_score: number;
  section_score: number; // 0-4
  section_percent: number;
};

// --- Section 3 (Career Competencies) ---
export type CareerCompetenciesSection = {
  weight: number;
  critical_thinking: SubScore;
  communication: SubScore;
  decision_making: SubScore;
  innovation: SubScore;
  section_score: number; // 1-4, mean of the four
  section_percent: number;
};

// --- Section 4 (Presentation Technique) ---
export type PresentationSection = {
  weight: number;
  section_score: number; // 0-4
  section_percent: number;
  notes: string;
};

export type FinalScore = {
  percent: number;
  top_strength: string;
  biggest_weakness: string;
  one_key_fix: string;
};

export type ScoreResponse = {
  scores: CriterionScore[];
  total_points: number;
  max_points: number;
  overall_percent: number; // now the final weighted percent (rounded)
  overall_level: RubricLevel;
  summary: string;
  strengths: string[];
  improvements: string[];
  followup_feedback: string;
  math_checks: MathCheck[];
  // 4-section weighted rubric
  pi_section_score: number; // 0-4
  pi_section_percent: number; // Section 1 (50%)
  analytical: AnalyticalSection | null; // Section 2 (25%)
  // Absent on sessions stored before this section existed.
  career_competencies?: CareerCompetenciesSection | null; // Section 3 (10%)
  presentation: PresentationSection | null; // Section 4 (15%)
  final: FinalScore | null;
};

export type FillerCount = { word: string; count: number };
export type CrutchCount = { phrase: string; count: number };
export type LongPause = { at_seconds: number; length_seconds: number };

export type DeliveryComponent = {
  label: string;
  score: number;
  hint: string;
  /** Shown but weighted lightly, currently only the sampled video eye-contact row. */
  advisory?: boolean;
};

export type SpeakerStat = {
  speaker: string;
  talk_seconds: number;
  talk_share: number;
  word_count: number;
  filler_count: number;
  pace_wpm: number;
};

export type Utterance = {
  speaker: string;
  text: string;
  start_seconds: number;
  end_seconds: number;
};

export type DeliveryMetrics = {
  duration_seconds: number;
  word_count: number;
  pace_wpm: number;
  pace_flag: "slow" | "good" | "fast";
  filler_count: number;
  filler_per_min: number;
  fillers: FillerCount[];
  crutch_phrases: CrutchCount[];
  pause_count: number;
  long_pauses: LongPause[];
  longest_pause_seconds: number;
  time_used_seconds: number;
  time_target_seconds: number;
  time_flag: "short" | "good" | "long";
  reading_signal: boolean;
  notes: string[];
  delivery_score: number;
  delivery_components: DeliveryComponent[];
  speakers: SpeakerStat[];
  dominated_by: string;
  balance_note: string;
};

export type DeliveryResponse = {
  transcript: string;
  metrics: DeliveryMetrics;
  utterances: Utterance[];
};

// How long we'll wait before calling a request dead, per class of work.
//
// WHY THESE EXIST AT ALL. `fetch` has no default timeout: if a request stalls,
// a phone that walked out of Wi-Fi range, a proxy that accepted the connection
// and then went quiet, a cold backend, the promise simply never settles. The
// loading screen then spins forever with no error, no retry, and no way back,
// which is indistinguishable to the student from the app being broken. A bounded
// wait turns that into a message they can act on.
//
// The numbers are set from what each call actually does, not a single global
// guess: transcription uploads audio and then polls a third party, so it is the
// slowest by a wide margin and is given the most room.
const TIMEOUT_MS = {
  quick: 20_000,      // catalog/config reads, local JSON, no model call
  model: 120_000,     // one LLM round trip (scenario, grading, blitz)
  transcribe: 300_000, // upload + provider polling; matches the server's own deadline
};

/** A user-facing message for a request that ran out of time, by class of work. */
function timeoutMessage(kind: keyof typeof TIMEOUT_MS): string {
  if (kind === "transcribe") {
    return "Your recording took too long to process. Check your connection and submit again. Your recording is still here.";
  }
  return "That took too long to come back. Check your connection and try again.";
}

/** The request never got an answer: offline, a network fault, or a timeout. */
export class UnreachableError extends Error {}

/**
 * `fetch` with a deadline. Aborts on timeout and re-throws as a plain-English
 * Error, so callers never have to distinguish an AbortError from a real failure.
 */
async function fetchWithTimeout(
  path: string,
  init: RequestInit,
  kind: keyof typeof TIMEOUT_MS,
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS[kind]);
  try {
    return await fetch(path, { ...init, signal: controller.signal });
  } catch (e) {
    // An abort we started is a timeout; anything else is a genuine network fault
    // (offline, DNS, TLS) and deserves its own wording.
    if (controller.signal.aborted) throw new UnreachableError(timeoutMessage(kind));
    throw new UnreachableError("We couldn't reach the server. Check your connection and try again.");
  } finally {
    clearTimeout(timer);
  }
}

async function throwIfError(res: Response): Promise<void> {
  if (res.ok) return;
  let detail = `HTTP ${res.status}`;
  try {
    const body = await res.json();
    if (body?.detail) detail = String(body.detail);
  } catch {
    /* non-JSON error body */
  }
  throw new Error(detail);
}

async function request<T>(
  path: string,
  init?: RequestInit,
  kind: keyof typeof TIMEOUT_MS = "quick",
): Promise<T> {
  const res = await fetchWithTimeout(path, { headers: { "Content-Type": "application/json" }, ...init }, kind);
  await throwIfError(res);
  return res.json() as Promise<T>;
}

/**
 * Reference data that is identical for every visitor and only changes when we
 * deploy: the event catalog, the domain list, and the 989-term study corpus.
 *
 * Nothing used to hold on to these, so every tab switch paid for them again and
 * the Study tab opened with a visible pause. What is cached here is the PROMISE,
 * not the result, which matters more than it sounds: two components mounting in
 * the same tick share one request instead of racing and firing two.
 *
 * A rejection is evicted. Caching a failure would mean one flaky load leaves the
 * tab broken for the rest of the session with no way to retry.
 */
const staticCache = new Map<string, Promise<unknown>>();

function cached<T>(key: string, run: () => Promise<T>): Promise<T> {
  const hit = staticCache.get(key) as Promise<T> | undefined;
  if (hit) return hit;
  const p = run().catch((e) => {
    staticCache.delete(key);
    throw e;
  });
  staticCache.set(key, p);
  return p;
}

/** Drop the memo. For tests, and for a "reload the data" affordance if we add one. */
export function clearStaticCache(): void {
  staticCache.clear();
}

/**
 * Warm the cache before anything asks for it. Called once at startup.
 *
 * The catalog and the domain list are small (about 3KB and 1KB gzipped) and go
 * out immediately. The corpus is 363KB gzipped, which is worth having ready but
 * not worth putting in front of the first paint, so it waits for an idle moment
 * and falls back to a short timer where requestIdleCallback is missing (Safari).
 * Failures are swallowed on purpose: this is an optimisation, and the real call
 * later will surface any error properly.
 */
export function prefetchStatic(): void {
  void getEvents().catch(() => {});
  void getDomains().catch(() => {});
  const warmCorpus = () => void getAllTerms().catch(() => {});
  const idle = (window as unknown as { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => void })
    .requestIdleCallback;
  if (idle) idle(warmCorpus, { timeout: 4000 });
  else window.setTimeout(warmCorpus, 1200);
}

export function getDomains(): Promise<DomainSummary[]> {
  return cached("framework", () => request<DomainSummary[]>("/api/framework"));
}

export function getEvents(): Promise<EventSummary[]> {
  return cached("events", () => request<EventSummary[]>("/api/events"));
}

// Site-wide totals. `show` is false until there are enough to be worth showing.
// `visible` names the totals that have cleared their own threshold on the server,
// in the order the landing page should prefer them.
export type PublicStatKey = "roleplays" | "blitzes" | "scenarios" | "quizzes" | "questions" | "cards";
export type PublicStats = Record<PublicStatKey, number> & { visible: PublicStatKey[]; show: boolean };

export function getPublicStats(): Promise<PublicStats> {
  return request<PublicStats>("/api/stats");
}

// A finished quiz round (count = questions answered) or a flipped-through deck
// (count = cards turned over), for the site-wide totals. Sent signed in or not:
// both work without an account, and nothing else counts a signed-out student.
// Fire-and-forget, a counter must never get in the way of studying.
export function reportStat(kind: "quiz" | "flashcards", count: number): void {
  if (count < 1) return;
  void request("/api/stats/report", { method: "POST", body: JSON.stringify({ kind, count }) }).catch(() => {});
}

// Study terms by id, a weak-term deck, a flagged set, or a course unit. Graded
// terms share their criterion's id, so a criterion id resolves here directly.
export function getTerms(ids: string[]): Promise<Term[]> {
  if (ids.length === 0) return Promise.resolve([]);
  // Once the corpus is in hand, a subset is a filter, not a request. Course units
  // and weak-term decks are opened and closed constantly, and each one used to be
  // a round trip for cards already sitting in memory.
  const whole = staticCache.get("terms") as Promise<Term[]> | undefined;
  if (whole) {
    return whole.then((all) => {
      const want = new Set(ids);
      const found = all.filter((t) => want.has(t.id));
      // An id the corpus does not carry means the two are out of step; ask the
      // server rather than quietly returning a short deck.
      return found.length === want.size ? found : request<Term[]>(termsUrl(ids));
    });
  }
  return cached(`terms:${[...ids].sort().join(",")}`, () => request<Term[]>(termsUrl(ids)));
}

function termsUrl(ids: string[]): string {
  return `/api/terms?ids=${encodeURIComponent(ids.join(","))}`;
}

// The whole study corpus, powers the flashcard library.
export function getAllTerms(): Promise<Term[]> {
  return cached("terms", () => request<Term[]>("/api/terms"));
}

// Admin QA page: verify the secret passphrase server-side (throws 404 when the
// admin page is disabled, i.e. no ADMIN_PASSPHRASE configured).
export function adminVerify(passphrase: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>("/api/admin/verify", {
    method: "POST",
    body: JSON.stringify({ passphrase }),
  });
}

export function postFeedback(body: {
  message: string;
  rating?: number | null;
  email?: string;
  page?: string;
}): Promise<{ status: string }> {
  return request<{ status: string }>("/api/feedback", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function postScenario(body: {
  event: string;
  request?: string;
  level: Level;
  mode: Mode;
  // Recent variety-combo signatures for this user+event (newest last) so the
  // backend can skip immediate repeats. Ignored on the free-text focus path.
  avoid?: string[];
  // Cached-scenario ids we've already been served, so the cache never repeats a
  // role-play for this browser. Signed-in users are also de-duped server-side.
  seen?: string[];
}): Promise<ScenarioResponse> {
  return request<ScenarioResponse>(
    "/api/scenario",
    { method: "POST", body: JSON.stringify(body) },
    "model",
  );
}

/**
 * Fetch one pooled scenario by id, the shared-challenge deep link (?s=<id>).
 *
 * Serves that exact role-play regardless of what this browser has already seen,
 * which is the point: a challenge is only fair if both people played the same one.
 * Throws on 404 when the link is stale.
 */
export function getScenarioById(scenarioId: string, mode: Mode): Promise<ScenarioResponse> {
  return request<ScenarioResponse>(
    `/api/scenario/${encodeURIComponent(scenarioId)}?mode=${encodeURIComponent(mode)}`,
  );
}

export function postScore(body: {
  scenario: string;
  criteria_ids: string[];
  response: string;
  followup_questions: string[];
  followup_answer: string;
  event?: string;
  // Section 3 (presentation) blends objective delivery metrics when spoken.
  spoken?: boolean;
  delivery_score?: number | null;
}): Promise<ScoreResponse> {
  return request<ScoreResponse>(
    "/api/score-content",
    { method: "POST", body: JSON.stringify(body) },
    "model",
  );
}

// --- Mastery Blitz (Phase 5) ----------------------------------------------

export type BlitzScenario = { id: string; text: string; domain_id?: string; topics?: string[] };
export type BlitzVerdict = "correct" | "partial" | "missed";
export type BlitzResult = { term_id: string; verdict: BlitzVerdict; note: string };

// --- quiz ------------------------------------------------------------------
// Multiple-choice questions from the pre-generated bank (backend/app/quiz.py).
// No model call runs behind this endpoint, so a quiz costs nothing to serve and
// needs no account and no allowance. The answer key and each option's rationale
// come down with the question: the client grades the pick and teaches the miss
// on the spot, with no round trip.

export type QuizOption = { id: string; text: string; correct: boolean; rationale: string };

export type QuizQuestion = {
  id: string;
  level: Level;
  domain_id: string;
  domain: string;
  topic: string;
  // The study terms this question is built from, what a result marks as studied.
  term_ids: string[];
  concepts: string[];
  format: string;
  question: string;
  options: QuizOption[];
};

// `counts` is what the bank holds per level, so the UI can disable a tier that
// has not been generated yet instead of opening an empty quiz.
export type QuizResponse = { questions: QuizQuestion[]; counts: Record<string, number> };

export function getQuiz(
  opts: { level?: Level; termIds?: string[]; domainIds?: string[]; exam?: string; count?: number } = {},
): Promise<QuizResponse> {
  const params = new URLSearchParams();
  if (opts.level) params.set("level", opts.level);
  if (opts.termIds?.length) params.set("ids", opts.termIds.join(","));
  if (opts.domainIds?.length) params.set("domains", opts.domainIds.join(","));
  // Expanded to its domains server-side: the widest exam is nine of them, more
  // than the client should be stuffing into a query string.
  if (opts.exam) params.set("exam", opts.exam);
  if (opts.count) params.set("count", String(opts.count));
  const qs = params.toString();
  return request<QuizResponse>(`/api/quiz${qs ? `?${qs}` : ""}`);
}

export function getBlitzScenarios(): Promise<BlitzScenario[]> {
  return request<BlitzScenario[]>("/api/blitz/scenarios");
}

export function postBlitzScore(body: {
  scenario: string;
  answers: { term_id: string; response: string }[];
}): Promise<{ results: BlitzResult[] }> {
  return request<{ results: BlitzResult[] }>(
    "/api/blitz-score",
    { method: "POST", body: JSON.stringify(body) },
    "model",
  );
}

// Transcript only (no delivery metrics), for spoken blitz answers, graded on content.
export async function postTranscribe(audio: Blob): Promise<string> {
  const ext = audio.type.includes("webm") ? "webm" : audio.type.includes("ogg") ? "ogg" : audio.type.includes("mp4") ? "mp4" : "dat";
  const fd = new FormData();
  fd.append("audio", audio, `blitz.${ext}`);
  const res = await fetchWithTimeout("/api/transcribe", { method: "POST", body: fd }, "transcribe");
  if (!res.ok) {
    let detail = "";
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      /* non-JSON */
    }
    throw new Error(detail || "Couldn't transcribe that recording.");
  }
  const body = (await res.json()) as { transcript: string };
  return body.transcript;
}

// Upload a recording for transcription + delivery metrics. FormData sets its own
// multipart Content-Type (with boundary), so we don't pass headers here.
export async function postDelivery(audio: Blob, targetSeconds = 450, diarize = false): Promise<DeliveryResponse> {
  const ext = audio.type.includes("webm") ? "webm" : audio.type.includes("ogg") ? "ogg" : audio.type.includes("mp4") ? "mp4" : "dat";
  const fd = new FormData();
  fd.append("audio", audio, `take.${ext}`);
  fd.append("target_seconds", String(targetSeconds));
  fd.append("diarize", String(diarize));
  const res = await fetchWithTimeout("/api/score-delivery", { method: "POST", body: fd }, "transcribe");
  if (!res.ok) {
    // Prefer the backend's specific reason (e.g. "silent or too short"); fall back
    // to a plain-English message when the body isn't JSON, which is what a raw
    // gateway 502/504 (proxy timeout, cold start) looks like, and where the bare
    // "HTTP 502" used to leak through to the user.
    let detail = "";
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      /* non-JSON error body (HTML gateway page) */
    }
    throw new Error(
      detail ||
        "We couldn't process your recording. It may have been silent, too short, or unclear. Find a quiet spot and record again.",
    );
  }
  return res.json() as Promise<DeliveryResponse>;
}

// --- usage caps + tiers ----------------------------------------------------
// Fetched before a session starts so the UI can show what's left up front,
// nobody should discover a cap halfway through a rep they've already prepped for.

export type Tier = "anonymous" | "free" | "pro";

// `limit: -1` means unlimited (render as "Unlimited", not as a number).
export type Allowance = { used: number; limit: number; remaining: number };

export type Usage = {
  tier: Tier;
  period: string; // "YYYY-MM"
  resets_on: string; // ISO date the allowance refills
  voice: Allowance;
  video: Allowance;
  typed_unlimited: boolean;
  video_beta: boolean;
  // Founding-user reward: signed up before the cutoff AND actually used the app.
  founder_eligible: boolean;
  founder_reward: string;
  founder_min_roleplays: number;
};

export const UNLIMITED = -1;

// --- video analysis (beta) -------------------------------------------------
// Observable checks only: eye contact, positive expression, off-frame. There is
// deliberately no confidence/charisma/emotion score in this shape, those can't
// be observed from sampled frames, and telling a nervous student they "seemed
// unconfident" is harmful feedback, not coaching.

export type VideoMetrics = {
  checks: number;
  eye_contact_count: number;
  eye_contact_percent: number;
  positive_expression_count: number;
  positive_expression_percent: number;
  off_frame_count: number;
  off_frame_percent: number;
  notes: string[];
  disclaimer: string;
  // How much the sampled frames moved the delivery score (signed, capped at ±4
  // server-side and scaled by how many frames we actually read). 0 when the
  // sample was too small to say anything, see delivery.video_adjustment.
  delivery_adjustment: number;
  adjusted_delivery_score: number | null;
  adjustment_reason: string;
  delivery_component: DeliveryComponent | null;
};

export type VideoFrame = { media_type: string; data: string };

// The calls themselves live in progress.ts, they carry an auth token, and this
// module is deliberately the anonymous-only surface. Only the types live here,
// next to the rest of the response shapes.
