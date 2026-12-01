// Mastery Blitz (Phase 5), a rapid drill over the flashcard terms. One short
// predetermined scenario; then, under a per-term timer, the student applies each
// term in DECA format (typed or spoken). The loop is model-free, the ONLY model
// call is a single batched grade at the END (fast/cheap). Spoken answers are
// transcribed in the background as they're captured, so nothing waits. Streak/score
// is session-local (sessionStorage), no accounts, no backend, per your scope.

import { useEffect, useMemo, useRef, useState } from "react";
import {
  getBlitzScenarios,
  postBlitzScore,
  postTranscribe,
  type BlitzResult,
  type BlitzScenario,
  type Term,
} from "./api";
import { markStudy, postActivity } from "./progress";
import { BTN_PRIMARY, BTN_SECONDARY, LogoLoader, useScrollLock } from "./ui";

const CAN_RECORD = typeof navigator !== "undefined" && !!navigator.mediaDevices && typeof MediaRecorder !== "undefined";
const SECONDS_PER_TERM = 60; // the time-pressure window
const TERMS_PER_BLITZ = 5;

type Phase = "intro" | "drill" | "scoring" | "results";
type Stats = { answered: number; correct: number; streak: number; best: number };

const ZERO: Stats = { answered: 0, correct: 0, streak: 0, best: 0 };

function loadStats(): Stats {
  try {
    const raw = sessionStorage.getItem("pic-blitz-stats");
    return raw ? { ...ZERO, ...(JSON.parse(raw) as Stats) } : ZERO;
  } catch {
    return ZERO;
  }
}
function saveStats(s: Stats) {
  try {
    sessionStorage.setItem("pic-blitz-stats", JSON.stringify(s));
  } catch {
    /* private mode, streak just won't persist across reopens */
  }
}

// The last instructional area drilled, so a student prepping one area doesn't
// have to re-pick it every round. A per-browser convenience, nothing depends on it.
function loadArea(): string {
  try {
    return localStorage.getItem("pic-blitz-area") ?? "";
  } catch {
    return "";
  }
}
function saveArea(id: string) {
  try {
    localStorage.setItem("pic-blitz-area", id);
  } catch {
    /* private mode, the pick just won't be remembered */
  }
}

type Area = { id: string; name: string; count: number };

// Pick n distinct random items.
function sample<T>(arr: T[], n: number): T[] {
  const a = [...arr];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a.slice(0, Math.min(n, a.length));
}

// Draw a round's terms so they sit together. A whole-course set spans many areas,
// and five unrelated terms cannot share a believable scenario. So pick one
// instructional area (weighted by how many cards it has), start from one topic in
// it, and fill the rest from the same area, nearest topics first.
function drawTerms(cards: Term[], area: string, n: number): Term[] {
  const inArea = area ? cards.filter((c) => c.domain_id === area) : cards;
  if (!inArea.length) return [];
  const anchor = inArea[Math.floor(Math.random() * inArea.length)];
  const sameDomain = inArea.filter((c) => c.domain_id === anchor.domain_id);
  const sameTopic = sample(sameDomain.filter((c) => c.topic === anchor.topic), n);
  const rest = sample(
    sameDomain.filter((c) => !sameTopic.includes(c)),
    n - sameTopic.length,
  );
  return [...sameTopic, ...rest];
}

// The scenario that best fits the terms being drilled: same area first, then the
// most topic overlap, with a random pick among ties so repeats stay fresh. Generic
// scenarios (no area) are only used when nothing tagged fits.
function pickScenario(pool: BlitzScenario[], terms: Term[]): BlitzScenario | null {
  if (!pool.length) return null;
  const domains = new Map<string, number>();
  for (const t of terms) domains.set(t.domain_id, (domains.get(t.domain_id) ?? 0) + 1);
  const topDomain = [...domains.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
  const topics = new Set(terms.filter((t) => t.domain_id === topDomain).map((t) => t.topic));
  let best = -1;
  let ties: BlitzScenario[] = [];
  for (const s of pool) {
    const score = s.domain_id && s.domain_id === topDomain ? 10 + 3 * (s.topics ?? []).filter((t) => topics.has(t)).length : 0;
    if (score > best) {
      best = score;
      ties = [s];
    } else if (score === best) ties.push(s);
  }
  return ties[Math.floor(Math.random() * ties.length)] ?? null;
}

export function MasteryBlitz({ cards, onClose, onResults }: {
  cards: Term[];
  onClose: () => void;
  // Told the verdicts once a round is graded (the study plan counts misses).
  onResults?: (results: BlitzResult[]) => void;
}) {
  // The instructional areas this card set spans. A whole-course Blitz covers
  // several, and five random draws lean toward whichever area has the most cards,
  // so the intro lets the student narrow the round to the one they're prepping.
  const areas = useMemo<Area[]>(() => {
    const m = new Map<string, Area>();
    for (const c of cards) {
      const a = m.get(c.domain_id);
      if (a) a.count += 1;
      else m.set(c.domain_id, { id: c.domain_id, name: c.domain, count: 1 });
    }
    return [...m.values()].sort((a, b) => a.name.localeCompare(b.name));
  }, [cards]);
  const [area, setArea] = useState(() => {
    const saved = loadArea();
    return cards.some((c) => c.domain_id === saved) ? saved : "";
  });
  // A set that fits in one round (a plan task) is drilled whole, even when it spans
  // areas: leaving a term out would make the task impossible to finish.
  const fits = cards.length <= TERMS_PER_BLITZ;
  // Only changeable on the intro, so the draw is fixed once the drill starts.
  const terms = useMemo(
    () => (fits ? sample(cards, TERMS_PER_BLITZ) : drawTerms(cards, area, TERMS_PER_BLITZ)),
    [cards, area, fits],
  );
  const [pool, setPool] = useState<BlitzScenario[] | null>(null);
  // Re-picked whenever the draw changes (the student can switch area on the intro),
  // so the scenario always fits the terms they are about to be asked.
  const scenario = useMemo(() => (pool ? pickScenario(pool, terms) : null), [pool, terms]);
  const [scenarioErr, setScenarioErr] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("intro");
  const [mode, setMode] = useState<"type" | "speak">("type");
  const [i, setI] = useState(0);
  const [answers, setAnswers] = useState<string[]>([]);
  // Spoken answers whose transcription failed. They are left out of grading: an
  // answer we never heard is not a wrong answer, and must not be scored as one.
  const [failed, setFailed] = useState<Set<number>>(() => new Set());
  const [secondsLeft, setSecondsLeft] = useState(SECONDS_PER_TERM);
  const [pending, setPending] = useState(0); // in-flight transcriptions
  const [results, setResults] = useState<BlitzResult[] | null>(null);
  const [scoreErr, setScoreErr] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [micErr, setMicErr] = useState<string | null>(null);

  // Fetch the scenario pool once and pick one.
  useEffect(() => {
    let active = true;
    getBlitzScenarios()
      .then((p) => active && setPool(p))
      .catch((e) => active && setScenarioErr(e instanceof Error ? e.message : String(e)));
    return () => {
      active = false;
    };
  }, []);

  // --- recorder (parent-owned so the timer can auto-stop it) ---------------
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  useEffect(
    () => () => {
      streamRef.current?.getTracks().forEach((t) => t.stop());
    },
    [],
  );

  async function startRec() {
    setMicErr(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const preferred = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"];
      const chosen = typeof MediaRecorder.isTypeSupported === "function" ? preferred.find((t) => MediaRecorder.isTypeSupported(t)) : undefined;
      const mr = chosen ? new MediaRecorder(stream, { mimeType: chosen }) : new MediaRecorder(stream);
      chunksRef.current = [];
      const idx = i; // this recording belongs to the current term
      mr.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      mr.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: mr.mimeType || chosen || "audio/mp4" });
        // Transcribe in the BACKGROUND so the drill keeps moving.
        setPending((p) => p + 1);
        postTranscribe(blob)
          .then((text) => {
            setAnswers((a) => { const n = [...a]; n[idx] = text; return n; });
            setFailed((f) => { const n = new Set(f); n.delete(idx); return n; });
          })
          .catch(() => {
            setAnswers((a) => { const n = [...a]; n[idx] = ""; return n; });
            setFailed((f) => new Set(f).add(idx));
          })
          .finally(() => setPending((p) => p - 1));
      };
      mr.start();
      recorderRef.current = mr;
      setRecording(true);
    } catch (e) {
      const name = e instanceof DOMException ? e.name : "";
      setMicErr(name === "NotAllowedError" ? "Mic blocked, allow access or switch to Type." : "Couldn't start the mic, switch to Type mode.");
    }
  }
  function stopRec() {
    if (recorderRef.current && recording) recorderRef.current.stop();
    recorderRef.current = null;
    setRecording(false);
  }

  // Advance to the next term (or finish). Kept in a ref so the interval always
  // calls the latest version without re-subscribing every tick.
  const advanceRef = useRef<() => void>(() => {});
  advanceRef.current = () => {
    if (recording) stopRec(); // locks the spoken answer (transcribes in background)
    if (i < terms.length - 1) setI(i + 1);
    else { setPhase("scoring"); }
  };

  // Per-term countdown.
  useEffect(() => {
    if (phase !== "drill") return;
    setSecondsLeft(SECONDS_PER_TERM);
    const t = window.setInterval(() => {
      setSecondsLeft((s) => {
        if (s <= 1) { window.clearInterval(t); advanceRef.current(); return 0; }
        return s - 1;
      });
    }, 1000);
    return () => window.clearInterval(t);
  }, [i, phase]);

  // Once the drill is done AND every background transcription has landed, fire the
  // single batched scoring call.
  const scoredRef = useRef(false);
  useEffect(() => {
    if (phase !== "scoring" || pending > 0 || scoredRef.current || !scenario) return;
    scoredRef.current = true;
    const heard = terms.map((t, k) => ({ t, k })).filter(({ k }) => !failed.has(k));
    if (heard.length === 0) {
      setScoreErr("none of your spoken answers could be transcribed. Check your mic, or run the round again in Type mode");
      setPhase("results");
      return;
    }
    postBlitzScore({
      scenario: scenario.text,
      answers: heard.map(({ t, k }) => ({ term_id: t.id, response: answers[k] ?? "" })),
    })
      .then((r) => {
        setResults(r.results);
        onResults?.(r.results);
        // Update the session streak/score in scenario order.
        const s = loadStats();
        for (const { t } of heard) {
          const res = r.results.find((x) => x.term_id === t.id);
          s.answered += 1;
          if (res?.verdict === "correct") { s.correct += 1; s.streak += 1; s.best = Math.max(s.best, s.streak); }
          else { s.streak = 0; }
        }
        saveStats(s);
        // Feed the verdicts into study progress. Until now a drill's result died in
        // sessionStorage, so you could blitz a term correct ten times and the app
        // still called it weak. Fire-and-forget: markStudy no-ops when signed out
        // and never throws, so recording can't break the results screen.
        void markStudy(r.results.map((x) => ({ term_id: x.term_id, evidence: "blitz", verdict: x.verdict })));
        void postActivity({
          kind: "blitz",
          term_ids: r.results.map((x) => x.term_id),
          score: r.results.filter((x) => x.verdict === "correct").length,
          total: r.results.length,
        });
        setPhase("results");
      })
      .catch((e) => { setScoreErr(e instanceof Error ? e.message : String(e)); setPhase("results"); });
  }, [phase, pending, scenario, terms, answers, failed]);

  const stats = phase === "results" ? loadStats() : null;

  // Closing mid-drill discards the round, so guard it. Kept in a ref so the Esc
  // handler (bound once on mount) always sees the current phase.
  const requestCloseRef = useRef<() => void>(() => {});
  requestCloseRef.current = () => {
    if (phase === "drill" || phase === "scoring") {
      if (!window.confirm("End the blitz now? This round won't be saved.")) return;
    }
    onClose();
  };

  // Modal a11y: focus the dialog on open, trap Tab inside it, close on Esc, and
  // restore focus to wherever the user was when it closes.
  useScrollLock();
  const dialogRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = dialogRef.current;
    if (!node) return;
    const prev = document.activeElement as HTMLElement | null;
    node.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); requestCloseRef.current(); return; }
      if (e.key !== "Tab") return;
      const f = node.querySelectorAll<HTMLElement>(
        'a[href],button:not([disabled]),textarea:not([disabled]),input:not([disabled]),select:not([disabled]),[tabindex]:not([tabindex="-1"])',
      );
      if (f.length === 0) { e.preventDefault(); node.focus(); return; }
      const first = f[0];
      const last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); prev?.focus?.(); };
  }, []);

  return (
    // A plain scrim rather than a backdrop blur: blurring the whole page behind a
    // panel that is changing on top of it costs a repaint of both every frame.
    <div className="fixed inset-0 z-50 flex overflow-y-auto overscroll-contain bg-slate-950/80 p-4" onClick={() => requestCloseRef.current()}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="Mastery Blitz"
        tabIndex={-1}
        className="pic-card-in m-auto w-full max-w-xl focus:outline-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-center justify-between">
          <span className="font-mono text-[11px] font-medium uppercase tracking-[0.18em] text-white/85">Mastery Blitz</span>
          <button onClick={() => requestCloseRef.current()} aria-label="Close Mastery Blitz" className="rounded-lg px-2 py-1 text-white/70 transition hover:bg-white/10 hover:text-white">✕</button>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900">
          {phase === "intro" && (
            <IntroPanel
              scenario={scenario}
              scenarioErr={scenarioErr}
              count={terms.length}
              mode={mode}
              onMode={setMode}
              areas={fits ? [] : areas}
              area={area}
              onArea={(id) => { setArea(id); saveArea(id); }}
              onStart={() => { setAnswers(terms.map(() => "")); setPhase("drill"); }}
            />
          )}

          {phase === "drill" && scenario && (
            <DrillPanel
              scenario={scenario.text}
              term={terms[i]}
              index={i}
              total={terms.length}
              secondsLeft={secondsLeft}
              mode={mode}
              value={answers[i] ?? ""}
              onChange={(v) => setAnswers((a) => { const n = [...a]; n[i] = v; return n; })}
              recording={recording}
              micErr={micErr}
              onStartRec={startRec}
              onStopRec={stopRec}
              onNext={() => advanceRef.current()}
              isLast={i === terms.length - 1}
            />
          )}

          {phase === "scoring" && (
            <div className="flex flex-col items-center py-10 text-center">
              <span className="pic-spin h-6 w-6 rounded-full border-2 border-indigo-300 border-t-indigo-600 dark:border-indigo-800 dark:border-t-indigo-300" aria-hidden />
              <p className="mt-4 text-sm font-medium text-slate-700 dark:text-slate-200">Grading your round…</p>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{pending > 0 ? "Finishing transcription…" : "One quick pass over all your answers."}</p>
            </div>
          )}

          {phase === "results" && (
            <ResultsPanel
              terms={terms}
              results={results}
              unheard={new Set(terms.filter((_, k) => failed.has(k)).map((t) => t.id))}
              scoreErr={scoreErr}
              stats={stats}
              onAgain={onClose}
            />
          )}
        </div>
      </div>
    </div>
  );
}

function ModePills({ mode, onMode }: { mode: "type" | "speak"; onMode: (m: "type" | "speak") => void }) {
  return (
    <div className="inline-flex rounded-lg bg-slate-100 p-0.5 font-mono text-xs dark:bg-slate-800">
      {(["type", "speak"] as const).map((m) => (
        <button
          key={m}
          disabled={m === "speak" && !CAN_RECORD}
          className={`tap rounded-md px-3 py-1.5 transition disabled:opacity-40 ${mode === m ? "bg-white font-medium text-slate-900 shadow-[0_1px_2px_rgba(15,23,42,0.12)] dark:bg-slate-700 dark:text-slate-100" : "text-slate-500 dark:text-slate-400"}`}
          onClick={() => onMode(m)}
        >
          {m === "type" ? "Type" : "Speak"}
        </button>
      ))}
    </div>
  );
}

function IntroPanel({ scenario, scenarioErr, count, mode, onMode, areas, area, onArea, onStart }: {
  scenario: BlitzScenario | null;
  scenarioErr: string | null;
  count: number;
  mode: "type" | "speak";
  onMode: (m: "type" | "speak") => void;
  areas: Area[];
  area: string;
  onArea: (id: string) => void;
  onStart: () => void;
}) {
  return (
    <div className="space-y-4">
      <div>
        <h2 className="font-display text-xl font-semibold text-slate-900 dark:text-slate-100">Ready to drill {count} terms?</h2>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
          You'll get one scenario, then each term with {SECONDS_PER_TERM}s to apply it: Define it, then Connect it to the scenario. Fast rounds; we grade the whole set at the end.
        </p>
      </div>
      {areas.length > 1 && (
        <div>
          <label htmlFor="blitz-area" className="font-mono text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Instructional area
          </label>
          <select
            id="blitz-area"
            value={area}
            onChange={(e) => onArea(e.target.value)}
            className="mt-1 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
          >
            <option value="">All areas, mixed</option>
            {areas.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} ({a.count})
              </option>
            ))}
          </select>
        </div>
      )}
      {scenarioErr ? (
        <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/40 dark:text-red-300">Couldn't load a scenario: {scenarioErr}</p>
      ) : (
        <div className="border-y border-slate-200 py-4 dark:border-slate-800">
          <div className="font-mono text-[10px] uppercase tracking-wider text-indigo-500">Your scenario</div>
          {scenario ? (
            <p className="mt-1 text-sm leading-relaxed text-slate-800 dark:text-slate-100">{scenario.text}</p>
          ) : (
            <div className="mt-2"><LogoLoader size={28} label="Loading a scenario" gap="bg-indigo-50 dark:bg-slate-900" /></div>
          )}
        </div>
      )}
      <div className="flex items-center justify-between">
        <ModePills mode={mode} onMode={onMode} />
        <button className={BTN_PRIMARY} disabled={!scenario} onClick={onStart}>Start the blitz</button>
      </div>
    </div>
  );
}

function DrillPanel(props: {
  scenario: string;
  term: Term;
  index: number;
  total: number;
  secondsLeft: number;
  mode: "type" | "speak";
  value: string;
  onChange: (v: string) => void;
  recording: boolean;
  micErr: string | null;
  onStartRec: () => void;
  onStopRec: () => void;
  onNext: () => void;
  isLast: boolean;
}) {
  const low = props.secondsLeft <= 10;
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <span className="font-mono text-xs tabular-nums text-slate-500 dark:text-slate-400">Term {props.index + 1} / {props.total}</span>
        <span
          role="timer"
          aria-label={`${props.secondsLeft} seconds left for this term`}
          className={`font-mono text-sm font-bold tabular-nums ${low ? "text-red-600 dark:text-red-400" : "text-slate-500 dark:text-slate-300"}`}
        >{props.secondsLeft}s</span>
      </div>
      {/* Announce each new term as the drill auto-advances (keyed so screen
          readers re-read it on change); the countdown itself stays queryable
          via role="timer" rather than announced every second. */}
      <span className="sr-only" role="status" aria-live="polite" key={props.index}>
        Term {props.index + 1} of {props.total}: {props.term.name}.
      </span>
      <div className="h-1 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800" aria-hidden="true">
        <div className={`h-full rounded-full origin-left transition-transform duration-1000 ease-linear ${low ? "bg-red-500" : "bg-indigo-500"}`} style={{ transform: `scaleX(${props.secondsLeft / SECONDS_PER_TERM})` }} />
      </div>

      <div className="rounded-lg bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">{props.scenario}</div>

      <div>
        <div className="font-mono text-[10px] uppercase tracking-wider text-indigo-500">Use this term, in context</div>
        <h2 className="mt-1 font-display text-2xl font-semibold text-slate-900 dark:text-slate-100">{props.term.name}</h2>
        {props.term.definition && <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{props.term.definition}</p>}
      </div>

      {props.mode === "type" ? (
        <textarea
          autoFocus
          value={props.value}
          onChange={(e) => props.onChange(e.target.value)}
          placeholder="Define it in a sentence, then connect it to the scenario…"
          className="h-28 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
        />
      ) : (
        <div className="rounded-lg border border-slate-200 px-4 py-4 dark:border-slate-800">
          {props.micErr && <div className="mb-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">{props.micErr}</div>}
          {props.recording ? (
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-2 text-sm font-medium text-red-700 dark:text-red-400"><span className="h-2.5 w-2.5 animate-pulse rounded-full bg-red-600" /> Recording…</span>
              <button className={BTN_SECONDARY} onClick={props.onStopRec}>Stop</button>
            </div>
          ) : props.value ? (
            <p className="text-sm text-emerald-700 dark:text-emerald-400">Answer captured. Next up.</p>
          ) : (
            <button onClick={props.onStartRec} className="inline-flex items-center gap-2 rounded-xl bg-red-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-red-700">
              <span className="h-2.5 w-2.5 rounded-full bg-white" /> Record your answer
            </button>
          )}
        </div>
      )}

      <div className="flex justify-end">
        <button className={BTN_PRIMARY} onClick={props.onNext}>{props.isLast ? "Finish & grade" : "Next term"}</button>
      </div>
    </div>
  );
}

function ResultsPanel({ terms, results, unheard, scoreErr, stats, onAgain }: {
  terms: Term[];
  results: BlitzResult[] | null;
  unheard: Set<string>;
  scoreErr: string | null;
  stats: Stats | null;
  onAgain: () => void;
}) {
  if (scoreErr || !results) {
    return (
      <div className="space-y-4 text-center">
        <p className="text-sm text-red-600 dark:text-red-400">Couldn't grade this round: {scoreErr ?? "no results"}.</p>
        <button className={BTN_PRIMARY} onClick={onAgain}>Close</button>
      </div>
    );
  }
  const correct = results.filter((r) => r.verdict === "correct").length;
  const partial = results.filter((r) => r.verdict === "partial").length;
  const tone: Record<string, string> = {
    correct: "text-emerald-600 dark:text-emerald-400",
    partial: "text-amber-600 dark:text-amber-400",
    missed: "text-red-600 dark:text-red-400",
    unheard: "text-slate-500 dark:text-slate-400",
  };
  const badge: Record<string, string> = { correct: "✓ Correct", partial: "~ Partial", missed: "✗ Missed", unheard: "Not graded" };
  return (
    <div className="space-y-4">
      <div className="flex items-end justify-between">
        <div>
          <div className="font-mono text-[11px] uppercase tracking-wider text-indigo-500">Round score</div>
          <div className="font-mono text-4xl font-bold leading-none text-slate-900 dark:text-slate-100">{correct}<span className="text-xl text-slate-300 dark:text-slate-600">/{results.length}</span></div>
          {partial > 0 && <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">plus {partial} partly right</div>}
        </div>
        {stats && (
          <div className="text-right text-xs text-slate-500 dark:text-slate-400">
            <div>Session streak: <span className="font-mono font-semibold text-slate-800 dark:text-slate-100">{stats.streak}</span></div>
            <div>Best: <span className="font-mono">{stats.best}</span> · {stats.correct}/{stats.answered} this session</div>
          </div>
        )}
      </div>

      <div className="max-h-72 overflow-y-auto border-t border-slate-200 dark:border-slate-800">
        {terms.map((t) => {
          const r = results.find((x) => x.term_id === t.id);
          // A spoken answer that never transcribed was not sent for grading.
          const v = unheard.has(t.id) ? "unheard" : r?.verdict ?? "missed";
          const note = v === "unheard" ? "We couldn't transcribe this answer, so it wasn't counted. Check your mic, or switch to Type." : r?.note;
          return (
            <div key={t.id} className="border-b border-slate-200 py-2.5 dark:border-slate-800">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-semibold text-slate-800 dark:text-slate-100">{t.name}</span>
                <span className={`shrink-0 text-xs font-medium ${tone[v]}`}>{badge[v]}</span>
              </div>
              {note && <p className="mt-1 text-xs leading-relaxed text-slate-600 dark:text-slate-300">{note}</p>}
            </div>
          );
        })}
      </div>

      <button className={`${BTN_PRIMARY} w-full`} onClick={onAgain}>Done</button>
    </div>
  );
}
