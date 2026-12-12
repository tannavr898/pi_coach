// The Email tab of the owner dashboard (/admin): what the reminder job is doing,
// and a composer for new-feature announcements. Announcements only ever reach
// people who opted in (enforced server-side, backend/app/email_routes.py).

import { useCallback, useEffect, useState } from "react";
import {
  adminEmailAudience,
  adminEmailCancel,
  adminEmailPreview,
  adminEmailQueue,
  adminEmailResults,
  adminEmailStatus,
  adminEmailTest,
  type EmailAudience,
  type EmailResults,
  type EmailStatus,
} from "./progress";
import { BTN_PRIMARY, BTN_SECONDARY, BTN_SMALL, Card, InlineLoader } from "./ui";

const INPUT =
  "mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100";
const LABEL = "text-xs font-medium text-slate-500 dark:text-slate-400";
const TEXT = "text-sm text-slate-600 dark:text-slate-300";
const HEAD = "font-display text-lg font-semibold text-slate-900 dark:text-slate-100";

const AUDIENCES: Record<EmailAudience, string> = {
  all: "All subscribers",
  away14: "Subscribers away 14 days or more",
  noplan: "Subscribers without a study plan",
};
const KINDS: Record<string, string> = {
  intro: "introductions", winback: "away notes", study: "study reminders", review: "review reminders",
  plan_nudge: "plan nudges", recap: "weekly recaps", chapter: "chapter updates", broadcast: "feature announcements",
};
const MODES: Record<string, string> = {
  off: "Off. Nothing is sent on a schedule.",
  dry_run: "Dry run. The job counts what it would send and sends nothing.",
  live: "Live. The hourly job sends email.",
};

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function AdminEmail({ pass }: { pass: string }) {
  const [status, setStatus] = useState<EmailStatus | null>(null);
  const [results, setResults] = useState<EmailResults | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [audience, setAudience] = useState<EmailAudience>("all");
  const [count, setCount] = useState<number | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [testTo, setTestTo] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);

  const reload = useCallback(() => {
    setError(null);
    adminEmailStatus(pass).then(setStatus).catch((e) => setError(errText(e)));
    adminEmailResults(pass).then(setResults).catch(() => setResults(null));
  }, [pass]);
  useEffect(() => { reload(); }, [reload]);
  useEffect(() => {
    let live = true;
    setCount(null);
    setConfirming(false);
    adminEmailAudience(pass, audience).then((r) => { if (live) setCount(r.count); }).catch(() => {});
    return () => { live = false; };
  }, [pass, audience]);

  const draft = { subject: subject.trim(), body: body.trim() };
  const ready = !!draft.subject && !!draft.body;
  function edit(set: (v: string) => void, value: string) {
    set(value);
    setPreview(null);
    setConfirming(false);
    setNote(null);
  }

  async function run(action: () => Promise<string | void>) {
    setBusy(true);
    setNote(null);
    try {
      const done = await action();
      if (done) setNote({ ok: true, text: done });
    } catch (e) {
      setNote({ ok: false, text: errText(e) });
    } finally {
      setBusy(false);
    }
  }

  if (error) {
    return (
      <div className="mx-auto max-w-2xl space-y-3">
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>
        <button type="button" className={BTN_SECONDARY} onClick={reload}>Try again</button>
      </div>
    );
  }
  if (!status) return <InlineLoader label="Loading email status" />;

  const upcoming = Object.entries(status.forecast.next_day).map(([k, n]) => `${n} ${KINDS[k] ?? k}`);

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <Card>
        <h2 className={HEAD}>Reminders</h2>
        <div className={`mt-2 space-y-1 ${TEXT}`}>
          <p>{MODES[status.mode] ?? `Unknown EMAIL_MODE "${status.mode}". Nothing is sent.`}</p>
          {!status.can_send && <p className="text-amber-700 dark:text-amber-400">Sending isn't configured: set RESEND_API_KEY and EMAIL_LINK_SECRET.</p>}
          <p>Sent today: {status.sent_today} of {status.daily_cap}. This month: {status.sent_month} of {status.monthly_cap}.</p>
          <p>
            Over the next day the rules would pick {status.forecast.total} reminder{status.forecast.total === 1 ? "" : "s"} across {status.forecast.accounts} confirmed accounts
            {upcoming.length ? `: ${upcoming.join(", ")}.` : "."}
          </p>
          <p>{status.forecast.subscribers} subscribed to new feature emails.</p>
        </div>
        <button type="button" className={`mt-3 ${BTN_SMALL}`} onClick={reload}>Refresh</button>
      </Card>

      {results && (
        <Card>
          <h2 className={HEAD}>Results, last {results.days} days</h2>
          {results.kinds.length === 0 ? (
            <p className={`mt-2 ${TEXT}`}>Nothing has been sent yet.</p>
          ) : (
            <>
              <div className="mt-2 overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-slate-500 dark:text-slate-400">
                    <tr>
                      <th className="py-1.5 pr-3 font-medium">Email</th>
                      <th className="py-1.5 pr-3 font-medium">Sent</th>
                      <th className="py-1.5 pr-3 font-medium">Failed</th>
                      <th className="py-1.5 font-medium">Came back within 3 days</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 text-slate-700 dark:divide-slate-800 dark:text-slate-300">
                    {results.kinds.map((r) => (
                      <tr key={r.kind}>
                        <td className="py-1.5 pr-3 capitalize">{KINDS[r.kind] ?? r.kind}</td>
                        <td className="py-1.5 pr-3">{r.sent}</td>
                        <td className="py-1.5 pr-3">{r.failed}</td>
                        <td className="py-1.5">{r.matured ? `${r.returned} of ${r.matured} (${Math.round((100 * r.returned) / r.matured)}%)` : "Too soon to tell"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                "Came back" means the person finished a role-play, quiz, Blitz, diagnostic or flashcard within 3 days after the email. Opens can't be measured in plain-text email. Only emails at least 3 days old are counted.
              </p>
            </>
          )}
        </Card>
      )}

      <Card>
        <h2 className={HEAD}>New feature announcement</h2>
        <p className={`mt-1 ${TEXT}`}>Plain text. Leave a blank line between paragraphs. A link to open PI Coach and the email settings link are added for you.</p>
        <div className="mt-4 space-y-3">
          <label className="block">
            <span className={LABEL}>Subject</span>
            <input value={subject} maxLength={150} onChange={(e) => edit(setSubject, e.target.value)} className={INPUT} />
          </label>
          <label className="block">
            <span className={LABEL}>Message</span>
            <textarea value={body} maxLength={5000} rows={8} onChange={(e) => edit(setBody, e.target.value)} className={INPUT} />
          </label>
          <label className="block">
            <span className={LABEL}>Audience</span>
            <select value={audience} onChange={(e) => setAudience(e.target.value as EmailAudience)} className={INPUT}>
              {Object.entries(AUDIENCES).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </select>
          </label>
          <div className="flex flex-wrap items-end gap-2">
            <button type="button" className={BTN_SECONDARY} disabled={!ready || busy} onClick={() => run(async () => { setPreview((await adminEmailPreview(pass, draft)).text); })}>
              Preview
            </button>
            <label className="block min-w-52 flex-1">
              <span className={LABEL}>Send a test to</span>
              <input type="email" value={testTo} onChange={(e) => setTestTo(e.target.value)} placeholder="you@example.com" className={INPUT} />
            </label>
            <button type="button" className={BTN_SECONDARY} disabled={!ready || busy || !testTo.trim() || !status.can_send} onClick={() => run(async () => { await adminEmailTest(pass, draft, testTo.trim()); return `Test sent to ${testTo.trim()}.`; })}>
              Send test
            </button>
          </div>
          {preview && <pre aria-label="Email preview" className="max-h-96 overflow-auto whitespace-pre-wrap rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">{preview}</pre>}
          {note && <p role={note.ok ? "status" : "alert"} className={`text-sm ${note.ok ? "text-emerald-700 dark:text-emerald-400" : "text-red-600 dark:text-red-400"}`}>{note.text}</p>}
          {confirming ? (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                className={BTN_PRIMARY}
                disabled={busy}
                onClick={() => run(async () => {
                  const r = await adminEmailQueue(pass, draft, audience, count ?? 0);
                  setSubject(""); setBody(""); setPreview(null); setConfirming(false);
                  reload();
                  return `Queued for ${r.count} ${r.count === 1 ? "person" : "people"}.`;
                })}
              >
                Yes, queue it for {count} {count === 1 ? "person" : "people"}
              </button>
              <button type="button" className={BTN_SECONDARY} onClick={() => setConfirming(false)}>Keep editing</button>
            </div>
          ) : (
            <button type="button" className={BTN_PRIMARY} disabled={!ready || busy || !count} onClick={() => setConfirming(true)}>
              {count === null ? "Counting the audience…" : count === 0 ? "Nobody in this audience yet" : "Queue announcement"}
            </button>
          )}
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Queued announcements go out in each person's daytime on whatever quota reminders leave, so a large list can take several days. Nothing leaves unless the mode is live.
          </p>
        </div>
      </Card>

      {status.broadcasts.length > 0 && (
        <Card>
          <h2 className={HEAD}>History</h2>
          <ul className="mt-2 divide-y divide-slate-200 dark:divide-slate-800">
            {status.broadcasts.map((b) => (
              <li key={b.id} className="flex items-center justify-between gap-3 py-2.5">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">{b.subject}</p>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    {new Date(b.created_at).toLocaleDateString()} · {AUDIENCES[b.audience]} · {b.status} · {b.sent} sent{b.failed ? `, ${b.failed} failed` : ""}
                  </p>
                </div>
                {b.status === "queued" && (
                  <button type="button" className={BTN_SMALL} disabled={busy} onClick={() => run(async () => { await adminEmailCancel(pass, b.id); reload(); return "Cancelled."; })}>
                    Cancel
                  </button>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
