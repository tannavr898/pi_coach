// Email settings, in two places: a section of Account settings, and the page
// behind the links at the bottom of every email (/email-preferences), which works
// signed out with the token in its address.
//
// The rules these settings feed are in backend/app/reminders.py.

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  getEmailPrefs,
  getLinkPrefs,
  saveEmailPrefs,
  saveLinkPrefs,
  unsubscribeByLink,
  type EmailPrefs,
  type EmailPrefsState,
} from "./progress";
import { BrandMark, BTN_PRIMARY, BTN_SECONDARY, Card, InlineLoader } from "./ui";

const CADENCE: [EmailPrefs["cadence"], string][] = [
  ["off", "Off"], ["weekly", "Weekly"], ["few", "A few a week"], ["daily", "Daily"],
];
const WINDOWS: [EmailPrefs["send_window"], string][] = [
  ["morning", "Morning"], ["afternoon", "After school"], ["evening", "Evening"],
];
const KINDS: ["study" | "inactivity" | "recap" | "chapter", string, string][] = [
  ["study", "Study reminders", "Today's plan tasks, flashcards due for review, or a nudge to make a plan."],
  ["recap", "Weekly recap", "On Sundays: what you did and what to work on next."],
  ["inactivity", "When you've been away", "A few notes over a month, then silence until you're back."],
  ["chapter", "Chapter updates", "Assignments, due dates and unread messages from your chapter."],
];

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function Segmented<T extends string>({ label, options, value, onChange }: {
  label: string;
  options: [T, string][];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div>
      <div className="text-xs font-medium text-slate-500 dark:text-slate-400">{label}</div>
      <div role="radiogroup" aria-label={label} className="mt-1 inline-flex flex-wrap gap-1 rounded-xl bg-slate-100 p-1 dark:bg-slate-800">
        {options.map(([key, text]) => (
          <button
            key={key}
            type="button"
            role="radio"
            aria-checked={value === key}
            onClick={() => onChange(key)}
            className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
              value === key
                ? "bg-white text-slate-900 shadow-sm dark:bg-slate-900 dark:text-slate-100"
                : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100"
            }`}
          >
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}

function Check({ checked, onChange, title, hint, disabled = false }: {
  checked: boolean;
  onChange: (v: boolean) => void;
  title: string;
  hint: string;
  disabled?: boolean;
}) {
  return (
    <label className={`flex items-start gap-2.5 ${disabled ? "opacity-50" : ""}`}>
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="mt-1 accent-indigo-600" />
      <span>
        <span className="block text-sm font-medium text-slate-900 dark:text-slate-100">{title}</span>
        <span className="block text-sm text-slate-600 dark:text-slate-400">{hint}</span>
      </span>
    </label>
  );
}

function PrefsForm({ saved, onSave }: { saved: EmailPrefsState; onSave: (p: EmailPrefs) => Promise<EmailPrefsState> }) {
  const [draft, setDraft] = useState<EmailPrefs>(saved);
  const [base, setBase] = useState(saved);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => { setDraft(saved); setBase(saved); }, [saved]);

  const keys: (keyof EmailPrefs)[] = ["cadence", "send_window", "study", "inactivity", "recap", "chapter", "features"];
  const changed = keys.some((k) => draft[k] !== base[k]);
  const off = draft.cadence === "off";
  function set<K extends keyof EmailPrefs>(key: K, value: EmailPrefs[K]) {
    setDraft((d) => ({ ...d, [key]: value }));
    setNote(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setNote(null);
    try {
      const next = await onSave(draft);
      setDraft(next);
      setBase(next);
      setNote({ ok: true, text: "Email settings saved." });
    } catch (err) {
      setNote({ ok: false, text: `Couldn't save: ${errText(err)}` });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="max-w-xl space-y-5">
      {base.suppressed && (
        <p role="status" className="text-sm text-amber-700 dark:text-amber-400">
          Emails to your address have bounced or were marked as spam, so we've stopped sending them. Contact us to turn them back on.
        </p>
      )}
      <Segmented label="Practice reminders" options={CADENCE} value={draft.cadence} onChange={(v) => set("cadence", v)} />
      {!off && (
        <>
          <div>
            <Segmented label="Send time" options={WINDOWS} value={draft.send_window} onChange={(v) => set("send_window", v)} />
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {base.timezone ? `In your timezone, ${base.timezone.replace(/_/g, " ")}.` : "In US Eastern time until you next visit signed in."} Never more than one reminder a day.
            </p>
          </div>
          <div className="space-y-3">
            {KINDS.map(([key, title, hint]) => (
              <Check key={key} checked={draft[key]} onChange={(v) => set(key, v)} title={title} hint={hint} />
            ))}
          </div>
        </>
      )}
      <div className="border-t border-slate-200 pt-4 dark:border-slate-800">
        <Check checked={draft.features} onChange={(v) => set("features", v)} title="New features" hint="An occasional email when something new arrives on PI Coach." />
      </div>
      {note && (
        <p role={note.ok ? "status" : "alert"} className={`text-sm ${note.ok ? "text-emerald-700 dark:text-emerald-400" : "text-red-600 dark:text-red-400"}`}>
          {note.text}
        </p>
      )}
      <button type="submit" disabled={busy || !changed} className={BTN_PRIMARY}>
        {busy ? "Saving…" : "Save email settings"}
      </button>
    </form>
  );
}

function useLoaded(load: () => Promise<EmailPrefsState>) {
  const [prefs, setPrefs] = useState<EmailPrefsState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(() => {
    setError(null);
    load().then(setPrefs).catch((e) => setError(errText(e)));
  }, [load]);
  useEffect(() => { reload(); }, [reload]);
  return { prefs, error, reload };
}

export function EmailRemindersSection() {
  const { prefs, error, reload } = useLoaded(getEmailPrefs);
  return (
    <Card>
      <h2 className="font-display text-lg font-semibold text-slate-900 dark:text-slate-100">Email reminders</h2>
      <p className="mt-1 max-w-prose text-sm text-slate-600 dark:text-slate-300">Choose what we send to help you keep practicing, and how often.</p>
      <div className="mt-4">
        {prefs ? (
          <PrefsForm saved={prefs} onSave={saveEmailPrefs} />
        ) : error ? (
          <div className="space-y-2">
            <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>
            <button type="button" className={BTN_SECONDARY} onClick={reload}>Try again</button>
          </div>
        ) : (
          <InlineLoader label="Loading your email settings" />
        )}
      </div>
    </Card>
  );
}

// --- /email-preferences -------------------------------------------------------

const UNSUBSCRIBE = {
  reminders: { ask: "Stop practice reminder emails?", done: "Practice reminders are off." },
  features: { ask: "Stop emails about new features?", done: "You won't get new feature emails." },
  all: { ask: "Stop all reminder and feature emails?", done: "All reminder and feature emails are off." },
} as const;

export function EmailPreferencesApp() {
  const [query] = useState(() => new URLSearchParams(window.location.search));
  const token = query.get("t") ?? "";
  const off = query.get("off");
  const list = off === "reminders" || off === "features" || off === "all" ? off : null;
  const load = useCallback(() => getLinkPrefs(token), [token]);
  const { prefs, error, reload } = useLoaded(load);
  const [state, setState] = useState<"ask" | "busy" | "done">("ask");
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    document.title = "Email settings, PI Coach";
    const saved = localStorage.getItem("pic-theme");
    const dark = saved ? saved === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.classList.toggle("dark", dark);
  }, []);

  async function unsubscribe() {
    if (!list) return;
    setState("busy");
    setFailed(null);
    try {
      await unsubscribeByLink(token, list);
      setState("done");
      reload();
    } catch (e) {
      setFailed(errText(e));
      setState("ask");
    }
  }

  return (
    <div className="min-h-dvh bg-white dark:bg-slate-900">
      <header className="border-b border-slate-200 dark:border-slate-800">
        <div className="mx-auto flex max-w-2xl items-center px-5 py-4">
          <a href="/" className="flex items-center gap-2.5">
            <BrandMark size={26} />
            <span className="font-display text-base font-semibold text-slate-900 dark:text-slate-100">PI Coach</span>
          </a>
        </div>
      </header>
      <main className="mx-auto max-w-2xl space-y-6 px-5 py-10">
        <h1 className="pic-title font-display text-2xl font-semibold tracking-[-0.03em]">Email settings</h1>
        {error ? (
          <div className="space-y-3">
            <p role="alert" className="text-sm text-slate-700 dark:text-slate-300">{error}</p>
            <a href="/account" className={BTN_PRIMARY}>Go to account settings</a>
          </div>
        ) : !prefs ? (
          <InlineLoader label="Loading your email settings" />
        ) : (
          <>
            {list && (
              <div className="space-y-3 border-b border-slate-200 pb-6 dark:border-slate-800">
                {state === "done" ? (
                  <p role="status" className="text-sm font-medium text-emerald-700 dark:text-emerald-400">{UNSUBSCRIBE[list].done}</p>
                ) : (
                  <>
                    <p className="text-sm text-slate-900 dark:text-slate-100">{UNSUBSCRIBE[list].ask}</p>
                    {failed && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{failed}</p>}
                    <button type="button" className={BTN_SECONDARY} disabled={state === "busy"} onClick={unsubscribe}>
                      {state === "busy" ? "Unsubscribing…" : "Unsubscribe"}
                    </button>
                  </>
                )}
              </div>
            )}
            <PrefsForm saved={prefs} onSave={(p) => saveLinkPrefs(token, p)} />
          </>
        )}
      </main>
    </div>
  );
}
