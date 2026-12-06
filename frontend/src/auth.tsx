// Auth context + modal, backed by Supabase's managed auth: email/password, or
// Google as a one-tap alternative. We never hand-roll sessions or password
// handling, supabase-js owns that; here we only expose a thin React surface
// (user, sign in/up/out, sign in with a provider) and a login dialog.
//
// Login is entirely optional: anonymous practice never touches this. When
// Supabase isn't configured (`ready === false`), the UI hides account features.

import { createContext, useContext, useEffect, useState, type FormEvent, type ReactNode } from "react";
import type { User } from "@supabase/supabase-js";
import { getSupabase } from "./supabase";
import { identifyUser, PH_MASK, resetIdentity, track } from "./analytics";
import { BTN_PRIMARY } from "./ui";

type AuthResult = { error?: string; needsConfirmation?: boolean };

// What the sign-up form collects beyond email and password. Sent as Supabase
// user_metadata so it survives an email-confirm round trip (no session exists
// until the link is clicked, maybe on another device); the backend's /api/me
// writes it into real rows the first time the account signs in.
export type SignupMeta = {
  first_name: string;
  last_name: string;
  pending_chapter?: { name: string; school_name: string; contact_email: string };
  // The unticked-by-default "email me about new features" box.
  email_features?: boolean;
};

// The Google path can't carry metadata through the provider hand-off, so the same
// details wait in localStorage and are applied after the redirect (chapter.tsx
// applyStashedSignup).
export const SIGNUP_STASH_KEY = "pic-signup-meta";

// The providers enabled in the Supabase dashboard. Adding another (Apple,
// Microsoft) is a dashboard change plus one entry here and in PROVIDER_BUTTONS
// below, nothing else in the flow is provider-specific.
export type OAuthProvider = "google";

type AuthState = {
  ready: boolean; // is Supabase login configured at all?
  loading: boolean; // initial session check in flight
  user: User | null;
  signUp: (email: string, password: string, meta?: SignupMeta) => Promise<AuthResult>;
  signIn: (email: string, password: string) => Promise<AuthResult>;
  // Hands the browser off to the provider; resolves only on failure, since
  // success navigates away from this page entirely.
  signInWithProvider: (provider: OAuthProvider) => Promise<AuthResult>;
  signOut: () => Promise<void>;
  // Emails a link that signs them in and lands on Account settings to pick a new
  // password. Resolves the same way whether or not the address has an account.
  sendPasswordReset: (email: string) => Promise<AuthResult>;
  // `current` is checked first when given; it is omitted on a reset link and for
  // an account that has only ever signed in with Google.
  changePassword: (next: string, current?: string) => Promise<AuthResult>;
  // `needsConfirmation` means the address changes once the emailed link is clicked.
  changeEmail: (email: string) => Promise<AuthResult>;
  // Whether this account has a password at all (false for Google-only accounts).
  hasPassword: boolean;
  // True from a password-reset link until they set a new password or move on.
  recovery: boolean;
  clearRecovery: () => void;
  // A failed provider hand-off we were redirected back with, surfaced only when
  // it left them actually signed out, see the AuthProvider effect.
  oauthError: string | null;
  dismissOAuthError: () => void;
};

const Ctx = createContext<AuthState | null>(null);

// --- OAuth return errors ----------------------------------------------------

// Params the provider hand-off writes onto our URL when it fails. `error` and
// `error_code` are what Supabase sends; `error_description` is the human string.
const OAUTH_ERROR_PARAMS = ["error", "error_code", "error_description", "error_uri"];

// What each failure actually means to a student, in their words. The default
// covers codes we haven't seen yet, never show them a raw `error_code`.
function explainOAuthError(code: string): string {
  if (code === "bad_oauth_state" || code === "flow_state_expired" || code === "flow_state_not_found") {
    // Overwhelmingly a stale sign-in link being replayed: the browser's Back
    // button after a completed sign-in, a second tab finishing a flow the first
    // one already consumed, or a consent screen left open long enough for the
    // hand-off to expire. All three are harmless, and in the common case they
    // are ALREADY signed in, which is why the caller checks for a session
    // before showing any of this.
    return "That sign-in link had already been used or had expired. Try signing in once more.";
  }
  if (code === "otp_expired") {
    // An emailed link (password reset, email change) opened late or a second time.
    return "That email link has expired or was already used. Request a new one and open it right away.";
  }
  if (code === "access_denied") return "Sign-in was cancelled. You can try again whenever you're ready.";
  if (code === "server_error") return "The sign-in provider had a problem. Please try again in a moment.";
  return "Something went wrong signing you in. Please try again.";
}

/**
 * Read (and REMOVE) an OAuth failure the provider left on our URL.
 *
 * Two reasons this has to exist. First, nothing else clears these params:
 * supabase-js on the implicit flow scrubs the URL *hash* it owns, and these
 * arrive in the query string, so `?error=invalid_request&error_code=bad_oauth_state`
 * would otherwise sit in the address bar for the rest of the session, and get
 * bookmarked, shared, and re-loaded. Second, a failed hand-off lands on the site
 * root with no explanation on screen at all; the student just finds themselves
 * logged out on the home page with a scary URL.
 *
 * Called at module load, deliberately: it must run before the Supabase client is
 * constructed (which happens after /api/config resolves) so nothing else has a
 * chance to rewrite the URL first.
 */
function consumeOAuthError(): { code: string; message: string } | null {
  try {
    const url = new URL(window.location.href);
    // Supabase uses the query string for a callback that failed before it could
    // resolve a redirect target, and the hash for implicit-flow errors after.
    const hash = new URLSearchParams(url.hash.replace(/^#/, ""));
    const code = url.searchParams.get("error_code") || hash.get("error_code")
      || url.searchParams.get("error") || hash.get("error");
    if (!code) return null;

    for (const k of OAUTH_ERROR_PARAMS) {
      url.searchParams.delete(k);
      hash.delete(k);
    }
    const rest = hash.toString();
    window.history.replaceState({}, "", `${url.pathname}${url.search}${rest ? `#${rest}` : ""}`);
    return { code, message: explainOAuthError(code) };
  } catch {
    return null; // malformed URL or no history API, never block boot over this
  }
}

// Captured once, at import, for the reason given above. Read by AuthProvider.
const OAUTH_RETURN_ERROR = typeof window !== "undefined" ? consumeOAuthError() : null;

// Whether this page load is the return trip from a password-reset email. Read at
// import for the same reason as above: supabase-js scrubs the hash once it has
// taken the session out of it, and its PASSWORD_RECOVERY event can fire before
// anything here is listening.
const RECOVERY_RETURN =
  typeof window !== "undefined" && /(^|[#&])type=recovery(&|$)/.test(window.location.hash);

// Where emailed account links (password reset, email change) bring people back to.
function accountUrl(): string {
  return `${window.location.origin}/account`;
}

/** The current URL, minus any OAuth error params, for use as a `redirectTo`. */
function cleanReturnUrl(): string {
  try {
    const url = new URL(window.location.href);
    for (const k of OAUTH_ERROR_PARAMS) url.searchParams.delete(k);
    return `${url.origin}${url.pathname}${url.search}`;
  } catch {
    return window.location.origin;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [loading, setLoading] = useState(true);
  const [user, setUser] = useState<User | null>(null);
  const [oauthError, setOauthError] = useState<string | null>(null);
  const [recovery, setRecovery] = useState(RECOVERY_RETURN);

  useEffect(() => {
    let unsub: (() => void) | undefined;
    let active = true;
    getSupabase().then((sb) => {
      if (!active) return;
      if (!sb) {
        setReady(false);
        setLoading(false);
        return;
      }
      setReady(true);
      sb.auth.getSession().then(({ data }) => {
        if (!active) return;
        const u = data.session?.user ?? null;
        setUser(u);
        if (u) identifyUser(u.id);
        setLoading(false);
        // A reset link that didn't produce a session (expired, already used) has
        // nothing to reset; the error banner below explains what happened.
        if (!u) setRecovery(false);
        // Resolve a failed provider hand-off only once we know whether it
        // actually cost them anything. The most common `bad_oauth_state` is a
        // replayed callback, Back button, or a second tab, on a flow that
        // already succeeded, so they land here signed in and there is nothing to
        // tell them. Showing a red banner over a working session would invent a
        // problem. Only a failure that left them signed OUT gets surfaced.
        if (OAUTH_RETURN_ERROR) {
          track("auth_oauth_failed", { code: OAUTH_RETURN_ERROR.code, recovered: !!u });
          if (!u) setOauthError(OAUTH_RETURN_ERROR.message);
        }
      });
      const { data } = sb.auth.onAuthStateChange((event, session) => {
        const u = session?.user ?? null;
        setUser(u);
        if (event === "PASSWORD_RECOVERY") setRecovery(true);
        // Covers sign-in, a sign-up that returns a session, token refresh, and a
        // session restored on reload. identify is idempotent, so re-calling with
        // the same id costs nothing. Sign-out is handled in signOut() below,
        // resetting here would also fire on transient null sessions.
        if (u) identifyUser(u.id);
        if (u) setOauthError(null); // a later success retires the earlier failure
      });
      unsub = () => data.subscription.unsubscribe();
    });
    return () => {
      active = false;
      unsub?.();
    };
  }, []);

  const signUp = async (email: string, password: string, meta?: SignupMeta): Promise<AuthResult> => {
    const sb = await getSupabase();
    if (!sb) return { error: "Accounts aren't available right now." };
    const { data, error } = await sb.auth.signUp({ email, password, options: meta ? { data: meta } : undefined });
    if (error) return { error: error.message };
    track("auth_signed_up", {});
    // With "confirm email" enabled, signUp returns a user but no active session
    // until they click the email link.
    if (!data.session) return { needsConfirmation: true };
    return {};
  };

  const signIn = async (email: string, password: string): Promise<AuthResult> => {
    const sb = await getSupabase();
    if (!sb) return { error: "Accounts aren't available right now." };
    const { error } = await sb.auth.signInWithPassword({ email, password });
    if (error) return { error: error.message };
    track("auth_signed_in", {});
    return {};
  };

  // Redirect-based OAuth. Nothing after a successful call runs, the tab is
  // already on the provider's consent screen, so the completion side lives
  // entirely in onAuthStateChange above, which fires once we are bounced back
  // with a session. That is also why there is no signed-up vs logged-in event
  // here: from our side the two are indistinguishable on an OAuth return, so we
  // record the attempt and let the person properties settle the rest.
  const signInWithProvider = async (provider: OAuthProvider): Promise<AuthResult> => {
    const sb = await getSupabase();
    if (!sb) return { error: "Accounts aren't available right now." };
    track("auth_oauth_started", { provider });
    const { error } = await sb.auth.signInWithOAuth({
      provider,
      options: {
        // Return to the exact page they left, query string included, so a
        // shared-challenge deep link survives the round trip, but with any
        // error params from a PREVIOUS failed attempt stripped. Carrying those
        // through would land a successful sign-in back on `?error=...` and show
        // the failure banner again, over a session that actually worked.
        redirectTo: cleanReturnUrl(),
      },
    });
    if (error) return { error: error.message };
    return {};
  };

  const signOut = async () => {
    const sb = await getSupabase();
    await sb?.auth.signOut();
    track("auth_signed_out", {});
    // After the event, so it's still attributed to the person who signed out.
    resetIdentity();
    setRecovery(false);
  };

  const sendPasswordReset = async (email: string): Promise<AuthResult> => {
    const sb = await getSupabase();
    if (!sb) return { error: "Accounts aren't available right now." };
    const { error } = await sb.auth.resetPasswordForEmail(email, { redirectTo: accountUrl() });
    if (error) return { error: error.message };
    track("auth_reset_requested", {});
    return {};
  };

  const changePassword = async (next: string, current?: string): Promise<AuthResult> => {
    const sb = await getSupabase();
    if (!sb || !user) return { error: "Accounts aren't available right now." };
    if (current !== undefined) {
      // supabase-js has no "check this password" call, so signing in again with
      // it is the check. It refreshes the session for the same account.
      const { error } = await sb.auth.signInWithPassword({ email: user.email ?? "", password: current });
      if (error) {
        return { error: error.status === 400 ? "That isn't your current password." : error.message };
      }
    }
    const { error } = await sb.auth.updateUser({ password: next });
    if (error) return { error: error.message };
    track("auth_password_changed", { via: current === undefined ? "link" : "settings" });
    // `recovery` is left alone: the settings page is still showing its reset
    // layout and clears the flag itself once they move on.
    return {};
  };

  const changeEmail = async (email: string): Promise<AuthResult> => {
    const sb = await getSupabase();
    if (!sb) return { error: "Accounts aren't available right now." };
    const { data, error } = await sb.auth.updateUser({ email }, { emailRedirectTo: accountUrl() });
    if (error) return { error: error.message };
    track("auth_email_change_requested", {});
    // With email confirmation on, the address only switches once the link is
    // clicked; until then Supabase holds it as `new_email`.
    return data.user?.new_email ? { needsConfirmation: true } : {};
  };

  // Google-only accounts have no email identity, so nothing to check a "current
  // password" against. `identities` can be absent on older sessions; the provider
  // list in app_metadata covers that.
  const providers = (user?.app_metadata?.providers as string[] | undefined) ?? [];
  const hasPassword = !!user && (
    (user.identities ?? []).some((i) => i.provider === "email") || providers.includes("email")
  );

  return (
    <Ctx.Provider
      value={{
        ready,
        loading,
        user,
        signUp,
        signIn,
        signInWithProvider,
        signOut,
        sendPasswordReset,
        changePassword,
        changeEmail,
        hasPassword,
        recovery,
        clearRecovery: () => setRecovery(false),
        oauthError,
        dismissOAuthError: () => setOauthError(null),
      }}
    >
      {children}
    </Ctx.Provider>
  );
}

export function useAuth(): AuthState {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth must be used within <AuthProvider>");
  return c;
}

// --- Login / sign-up dialog -------------------------------------------------

// Google's mark, inlined rather than fetched: the button must not depend on a
// third-party request that an ad blocker or a school network can drop, which
// would leave a nameless white square. The four fills are Google's brand colors,
// fixed by their branding guidelines, they do not follow our theme.
function GoogleMark() {
  return (
    <svg width="16" height="16" viewBox="0 0 18 18" aria-hidden className="shrink-0">
      <path fill="#4285F4" d="M17.64 9.2c0-.64-.06-1.25-.16-1.84H9v3.48h4.84a4.14 4.14 0 0 1-1.8 2.72v2.26h2.92c1.7-1.57 2.68-3.88 2.68-6.62Z" />
      <path fill="#34A853" d="M9 18c2.43 0 4.47-.8 5.96-2.18l-2.92-2.26c-.8.54-1.84.86-3.04.86-2.34 0-4.32-1.58-5.03-3.7H.96v2.33A9 9 0 0 0 9 18Z" />
      <path fill="#FBBC05" d="M3.97 10.72a5.4 5.4 0 0 1 0-3.44V4.95H.96a9 9 0 0 0 0 8.1l3.01-2.33Z" />
      <path fill="#EA4335" d="M9 3.58c1.32 0 2.5.45 3.44 1.35l2.58-2.58C13.46.89 11.43 0 9 0A9 9 0 0 0 .96 4.95l3.01 2.33C4.68 5.16 6.66 3.58 9 3.58Z" />
    </svg>
  );
}

const PROVIDER_BUTTONS: { id: OAuthProvider; label: string; icon: ReactNode }[] = [
  { id: "google", label: "Google", icon: <GoogleMark /> },
];

export function AuthModal({
  open,
  initialTab = "signup",
  reason,
  onClose,
  onAuthed,
}: {
  open: boolean;
  initialTab?: "signup" | "login";
  reason?: string;
  onClose: () => void;
  // `kind` tells the caller where to land: an advisor goes to their chapter.
  onAuthed?: (mode: "signup" | "login", kind?: "student" | "advisor") => void;
}) {
  const { signIn, signUp, signInWithProvider, sendPasswordReset } = useAuth();
  const [tab, setTab] = useState<"signup" | "login">(initialTab);
  // The forgot-password detour off the login tab: the email form, then a
  // "check your email" confirmation.
  const [reset, setReset] = useState<"off" | "form" | "sent">("off");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [kind, setKind] = useState<"student" | "advisor">("student");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [chapterName, setChapterName] = useState("");
  const [schoolName, setSchoolName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [featureEmails, setFeatureEmails] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmSent, setConfirmSent] = useState(false);

  useEffect(() => {
    if (open) {
      setTab(initialTab);
      setError(null);
      setConfirmSent(false);
      setBusy(false);
      setReset("off");
    }
  }, [open, initialTab]);

  if (!open) return null;

  async function submitReset(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    const res = await sendPasswordReset(email.trim());
    setBusy(false);
    if (res.error) {
      setError(res.error);
      return;
    }
    setReset("sent");
  }

  // On success the browser leaves for the provider, so `busy` is deliberately
  // never cleared: it keeps the form disabled through the hand-off instead of
  // flickering back to interactive while the page is already navigating.
  async function startProvider(provider: OAuthProvider) {
    setError(null);
    if (tab === "signup") {
      // Names (and a chapter) still have to come from somewhere; Google can't
      // carry them, so they wait in localStorage for the return trip. Without a
      // name we still let them through, the name prompt catches them after.
      if (kind === "advisor" && !signupMeta(true)) return;
      const meta = signupMeta(false);
      try {
        if (meta) localStorage.setItem(SIGNUP_STASH_KEY, JSON.stringify(meta));
      } catch { /* private mode: the name prompt covers it */ }
    }
    setBusy(true);
    const res = await signInWithProvider(provider);
    if (res.error) {
      setError(res.error);
      setBusy(false);
    }
  }

  // The sign-up extras, or null (with the error shown) when something required
  // is missing. `strict` also demands the names, which the email path always does.
  function signupMeta(strict: boolean): SignupMeta | null {
    const first = firstName.trim();
    const last = lastName.trim();
    if (strict && (!first || !last)) {
      setError("Enter your first and last name.");
      return null;
    }
    const meta: SignupMeta = { first_name: first, last_name: last };
    if (kind === "advisor") {
      const ch = { name: chapterName.trim(), school_name: schoolName.trim(), contact_email: (contactEmail || email).trim() };
      if (ch.name.length < 2 || ch.school_name.length < 2 || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(ch.contact_email)) {
        setError("Fill in the chapter name, school, and a contact email.");
        return null;
      }
      meta.pending_chapter = ch;
    }
    if (featureEmails) meta.email_features = true;
    return first || last || meta.pending_chapter || meta.email_features ? meta : null;
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    let meta: SignupMeta | undefined;
    if (tab === "signup") {
      const m = signupMeta(true);
      if (!m) return;
      meta = m;
    }
    setBusy(true);
    const res = tab === "signup" ? await signUp(email.trim(), password, meta) : await signIn(email.trim(), password);
    setBusy(false);
    if (res.error) {
      setError(res.error);
      return;
    }
    if (res.needsConfirmation) {
      setConfirmSent(true);
      return;
    }
    // Signed in, a session is active.
    onAuthed?.(tab, tab === "signup" ? kind : undefined);
    onClose();
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto overscroll-contain bg-slate-900/50 p-4 backdrop-blur-sm sm:items-center"
      onClick={onClose}
    >
      <div
        className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        {confirmSent ? (
          <div className="text-center">
            <h2 className="mt-2 font-display text-lg font-semibold text-slate-900 dark:text-slate-100">Check your email</h2>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
              We sent a confirmation link to <strong className={`font-semibold ${PH_MASK}`}>{email}</strong>. Click it, then come back and log in.
            </p>
            <button className={`mt-5 w-full ${BTN_PRIMARY}`} onClick={onClose}>
              Got it
            </button>
          </div>
        ) : reset === "sent" ? (
          <div className="text-center">
            <h2 className="mt-2 font-display text-lg font-semibold text-slate-900 dark:text-slate-100">Check your email</h2>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
              If <strong className={`font-semibold ${PH_MASK}`}>{email.trim()}</strong> has an account, a link to reset your password is on its way. It can take a minute, and it may land in spam.
            </p>
            <button className={`mt-5 w-full ${BTN_PRIMARY}`} onClick={onClose}>
              Got it
            </button>
          </div>
        ) : reset === "form" ? (
          <>
            <div className="flex items-center justify-between">
              <h2 className="font-display text-lg font-semibold text-slate-900 dark:text-slate-100">Reset your password</h2>
              <button
                onClick={onClose}
                aria-label="Close"
                className="rounded-lg px-2 py-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
              >
                ✕
              </button>
            </div>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
              Enter the email you signed up with and we'll send you a link to choose a new password.
            </p>
            <form onSubmit={submitReset} className="mt-4 space-y-3">
              <label className="block">
                <span className="text-xs font-medium text-slate-500 dark:text-slate-400">Email</span>
                <input
                  type="email"
                  required
                  autoFocus
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  placeholder="you@school.edu"
                />
              </label>
              {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}
              <button type="submit" disabled={busy} className={`w-full ${BTN_PRIMARY}`}>
                {busy ? "Sending…" : "Send reset link"}
              </button>
            </form>
            <p className="mt-3 text-center text-xs text-slate-500 dark:text-slate-400">
              <button className="font-semibold text-indigo-600 hover:underline dark:text-indigo-400" onClick={() => { setReset("off"); setError(null); }}>
                Back to log in
              </button>
            </p>
          </>
        ) : (
          <>
            <div className="flex items-center justify-between">
              <h2 className="font-display text-lg font-semibold text-slate-900 dark:text-slate-100">
                {tab === "signup" ? "Create your account" : "Welcome back"}
              </h2>
              <button
                onClick={onClose}
                aria-label="Close"
                className="rounded-lg px-2 py-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
              >
                ✕
              </button>
            </div>
            {reason && <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{reason}</p>}

            {tab === "signup" && (
              <div className="mt-4 space-y-3">
                <div role="radiogroup" aria-label="I'm signing up as" className="grid grid-cols-2 gap-1 rounded-xl bg-slate-100 p-1 dark:bg-slate-800">
                  {([["student", "Student"], ["advisor", "Chapter advisor"]] as const).map(([k, label]) => (
                    <button
                      key={k}
                      type="button"
                      role="radio"
                      aria-checked={kind === k}
                      onClick={() => { setKind(k); setError(null); }}
                      className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                        kind === k
                          ? "bg-white text-slate-900 shadow-sm dark:bg-slate-900 dark:text-slate-100"
                          : "text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <label className="block">
                    <span className="text-xs font-medium text-slate-500 dark:text-slate-400">First name</span>
                    <input value={firstName} onChange={(e) => setFirstName(e.target.value)} maxLength={40} autoComplete="given-name" className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" />
                  </label>
                  <label className="block">
                    <span className="text-xs font-medium text-slate-500 dark:text-slate-400">Last name</span>
                    <input value={lastName} onChange={(e) => setLastName(e.target.value)} maxLength={40} autoComplete="family-name" className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" />
                  </label>
                </div>
                {kind === "advisor" && (
                  <div className="space-y-3 rounded-xl border border-slate-200 p-3 dark:border-slate-800">
                    <p className="text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                      Register your chapter. We review new chapters before students can join, usually within a day.
                    </p>
                    <label className="block">
                      <span className="text-xs font-medium text-slate-500 dark:text-slate-400">Chapter name</span>
                      <input value={chapterName} onChange={(e) => setChapterName(e.target.value)} maxLength={80} placeholder="Northview DECA" className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" />
                    </label>
                    <label className="block">
                      <span className="text-xs font-medium text-slate-500 dark:text-slate-400">School name</span>
                      <input value={schoolName} onChange={(e) => setSchoolName(e.target.value)} maxLength={120} placeholder="Northview High School" className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" />
                    </label>
                    <label className="block">
                      <span className="text-xs font-medium text-slate-500 dark:text-slate-400">Chapter contact email</span>
                      <input type="email" value={contactEmail} onChange={(e) => setContactEmail(e.target.value)} maxLength={200} placeholder="Defaults to your account email" className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" />
                    </label>
                  </div>
                )}
                <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                  <input type="checkbox" checked={featureEmails} onChange={(e) => setFeatureEmails(e.target.checked)} className="mt-0.5 accent-indigo-600" />
                  <span>Email me about new PI Coach features</span>
                </label>
                <p className="text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                  We also send practice reminders. You can change how often, or turn them off, in account settings or from any email. By signing up you agree to our{" "}
                  <a href="/terms" target="_blank" rel="noreferrer" className="font-semibold text-indigo-600 hover:underline dark:text-indigo-400">Terms</a> and{" "}
                  <a href="/privacy" target="_blank" rel="noreferrer" className="font-semibold text-indigo-600 hover:underline dark:text-indigo-400">Privacy Policy</a>.
                </p>
              </div>
            )}

            <div className="mt-4 space-y-2">
              {PROVIDER_BUTTONS.map(({ id, label, icon }) => (
                <button
                  key={id}
                  type="button"
                  disabled={busy}
                  onClick={() => startProvider(id)}
                  className="inline-flex w-full items-center justify-center gap-2.5 rounded-xl border border-slate-300 bg-white px-5 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600 disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  {icon}
                  {tab === "signup" ? `Sign up with ${label}` : `Log in with ${label}`}
                </button>
              ))}
            </div>

            <div className="my-4 flex items-center gap-3" aria-hidden>
              <span className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
              <span className="font-mono text-[10px] uppercase tracking-wider text-slate-400">or</span>
              <span className="h-px flex-1 bg-slate-200 dark:bg-slate-800" />
            </div>

            <form onSubmit={submit} className="space-y-3">
              <label className="block">
                <span className="text-xs font-medium text-slate-500 dark:text-slate-400">Email</span>
                <input
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  placeholder="you@school.edu"
                />
              </label>
              <label className="block">
                <span className="text-xs font-medium text-slate-500 dark:text-slate-400">Password</span>
                <input
                  type="password"
                  required
                  minLength={6}
                  autoComplete={tab === "signup" ? "new-password" : "current-password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  placeholder={tab === "signup" ? "At least 6 characters" : "Your password"}
                />
              </label>
              {tab === "login" && (
                <div className="-mt-1 text-right">
                  <button
                    type="button"
                    onClick={() => { setReset("form"); setError(null); }}
                    className="text-xs font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
                  >
                    Forgot your password?
                  </button>
                </div>
              )}

              {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}

              <button type="submit" disabled={busy} className={`w-full ${BTN_PRIMARY}`}>
                {busy ? "…" : tab === "signup" ? "Create account" : "Log in"}
              </button>
            </form>

            <p className="mt-3 text-center text-xs text-slate-500 dark:text-slate-400">
              {tab === "signup" ? (
                <>
                  Already have an account?{" "}
                  <button className="font-semibold text-indigo-600 hover:underline dark:text-indigo-400" onClick={() => { setTab("login"); setError(null); }}>
                    Log in
                  </button>
                </>
              ) : (
                <>
                  New here?{" "}
                  <button className="font-semibold text-indigo-600 hover:underline dark:text-indigo-400" onClick={() => { setTab("signup"); setError(null); }}>
                    Create an account
                  </button>
                </>
              )}
            </p>
            <p className="mt-3 text-center text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
              We store your email, name, practice history and email settings. If you join a chapter, its managers can see your progress. Signing in is optional; you can keep practicing without an account.
            </p>
          </>
        )}
      </div>
    </div>
  );
}
