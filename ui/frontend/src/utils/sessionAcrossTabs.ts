/*
 * A browser's Evidence Lab tabs share one sign-in: the httpOnly session
 * cookie. These keep the tabs in step through localStorage, which holds only
 * times, never anything about the person or the session:
 *
 * - when the person was last active in any tab, so a tab left alone does not
 *   sign out a tab that is in use;
 * - when a tab last signed out or signed in, so the other tabs follow.
 *
 * The browser tells the other tabs when a value changes (the "storage" event);
 * the tab that wrote it is not told.
 */

const LAST_ACTIVITY_KEY = 'evidencelab_last_activity';
const SIGNED_OUT_KEY = 'evidencelab_signed_out';
const SIGNED_IN_KEY = 'evidencelab_signed_in';

/** How often, at most, a tab writes its activity time (scrolling fires often). */
const ACTIVITY_WRITE_INTERVAL_MS = 1000;

/** Why a tab signed out: its session timed out, or the person signed out. */
export type SignOutReason = 'timeout' | 'sign-out';

function storedTime(key: string): number {
  const value = Number(window.localStorage.getItem(key));
  return Number.isFinite(value) ? value : 0;
}

/**
 * The stored activity time, unless it is later than NOW: then the computer's
 * clock went back, and the time is ignored so it cannot put off the timeout.
 */
function storedActivity(now: number): number {
  const stored = storedTime(LAST_ACTIVITY_KEY);
  return stored > now ? 0 : stored;
}

/** Record that the person was active in this tab at AT. */
export function recordActivity(at: number = Date.now()): void {
  const stored = storedTime(LAST_ACTIVITY_KEY);
  if (stored <= at && at - stored < ACTIVITY_WRITE_INTERVAL_MS) return;
  window.localStorage.setItem(LAST_ACTIVITY_KEY, String(at));
}

/** The later of OWN_LAST (this tab's last activity) and any tab's. */
export function lastActivityInAnyTab(ownLast: number): number {
  return Math.max(ownLast, storedActivity(Date.now()));
}

/**
 * Write KEY so the other tabs hear of it even when the same value was written
 * before: removing it first makes the write a change.
 */
function announce(key: string, value: string): void {
  window.localStorage.removeItem(key);
  window.localStorage.setItem(key, value);
}

/** Tell the other tabs this tab signed out, and why. */
export function announceSignOut(reason: SignOutReason): void {
  announce(SIGNED_OUT_KEY, JSON.stringify({ at: Date.now(), reason }));
}

/** Tell the other tabs this tab found the person signed in. */
export function announceSignIn(): void {
  announce(SIGNED_IN_KEY, String(Date.now()));
}

export interface OtherTabsHandlers {
  onSignedOut: (reason: SignOutReason) => void;
  onSignedIn: () => void;
}

function signOutReason(value: string): SignOutReason {
  const parsed = JSON.parse(value) as { reason?: unknown };
  return parsed.reason === 'timeout' ? 'timeout' : 'sign-out';
}

/** Call HANDLERS when another tab signs out or in; returns the way to stop. */
export function listenToOtherTabs(handlers: OtherTabsHandlers): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.newValue === null) return;
    if (event.key === SIGNED_OUT_KEY) handlers.onSignedOut(signOutReason(event.newValue));
    if (event.key === SIGNED_IN_KEY) handlers.onSignedIn();
  };
  window.addEventListener('storage', onStorage);
  return () => window.removeEventListener('storage', onStorage);
}
