import API_BASE_URL from '../config';

export type OAuthProvider = 'google' | 'microsoft';

/** The provider's name as people know it. */
export function providerName(provider: OAuthProvider): string {
  return provider === 'google' ? 'Google' : 'Microsoft';
}

/** The ways to sign in that the backend offers (GET /config/auth-status). */
export interface AuthStatus {
  email_login_disabled: boolean;
  google_oauth_enabled: boolean;
  microsoft_oauth_enabled: boolean;
}

/**
 * The only way to sign in, when email login is off and exactly one OAuth
 * provider is set up; otherwise null.
 */
export function onlyOAuthProvider(status: AuthStatus): OAuthProvider | null {
  if (!status.email_login_disabled) return null;
  const enabled: OAuthProvider[] = [];
  if (status.google_oauth_enabled) enabled.push('google');
  if (status.microsoft_oauth_enabled) enabled.push('microsoft');
  return enabled.length === 1 ? enabled[0] : null;
}

/**
 * Where each provider's sign-in page lives: the authorize endpoints of
 * httpx-oauth, which builds the address the backend returns.
 */
function signInHost(provider: OAuthProvider): string {
  return provider === 'google' ? 'accounts.google.com' : 'login.microsoftonline.com';
}

/**
 * ADDRESS, once it is PROVIDER's own sign-in page over HTTPS. The browser is
 * sent there with no click, so nothing else (another site, a javascript: or
 * data: address) is ever followed, whatever the response says.
 */
export function checkedSignInAddress(provider: OAuthProvider, address: unknown): string {
  const refused = new Error(
    `Could not start ${providerName(provider)} sign-in: the sign-in address is not ` +
      `${providerName(provider)}'s. Please contact the site's administrator.`,
  );
  if (typeof address !== 'string') throw refused;
  let url: URL;
  try {
    url = new URL(address);
  } catch {
    throw refused;
  }
  if (url.protocol !== 'https:' || url.host !== signInHost(provider)) throw refused;
  return url.href;
}

// The request that clears the sign-in cookie, while one is under way.
let signOutRequest: Promise<void> = Promise.resolve();

/**
 * Make trips to a provider wait for REQUEST, the one that clears the sign-in
 * cookie. Leaving the page first would cancel it, and the old session would
 * outlive the sign-out. A failed request does not hold them up.
 */
export function holdSignInUntilSignedOut(request: Promise<unknown>): void {
  signOutRequest = request.then(
    () => undefined,
    () => undefined,
  );
}

export interface SignInOptions {
  /**
   * Ask the provider to show its account picker rather than sign in, without
   * asking, an account it already knows.
   */
  pickAccount?: boolean;
}

/**
 * Send the browser to PROVIDER's sign-in page. The current path and query go
 * through the signed state token so the callback brings the user back here.
 * Throws when the backend gives no sign-in address, or one that is not the
 * provider's (see checkedSignInAddress).
 */
export async function startOAuthSignIn(
  provider: OAuthProvider,
  { pickAccount = false }: SignInOptions = {},
): Promise<void> {
  await signOutRequest;
  const returnTo = window.location.pathname + window.location.search;
  const prompt = pickAccount ? '&prompt=select_account' : '';
  const authorizeUrl =
    `${API_BASE_URL}/auth/${provider}/authorize?return_to=${encodeURIComponent(returnTo)}${prompt}`;
  const res = await fetch(authorizeUrl, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  const data = res.ok ? await res.json() : {};
  if (!data.authorization_url) {
    throw new Error(
      `Could not start ${providerName(provider)} sign-in (HTTP ${res.status}). Please try again.`,
    );
  }
  window.location.href = checkedSignInAddress(provider, data.authorization_url);
}

/*
 * How the sign-in screen of this browser tab goes to the only provider by
 * itself (only on sites whose one way to sign in is Microsoft or Google; see
 * onlyOAuthProvider). Nothing stored: it goes. "pick-account": it goes, and
 * asks the provider for its account picker. "pick-account-when-back": the
 * same, but only once the person comes back to the tab (see
 * whenPersonReturns). "paused": it shows the button.
 */
const AUTO_SIGN_IN_KEY = 'evidencelab_auto_sign_in';
const PAUSED = 'paused';
const PICK_ACCOUNT = 'pick-account';
const PICK_ACCOUNT_WHEN_BACK = 'pick-account-when-back';

/**
 * Stop the sign-in screen going to the provider by itself in this browser tab
 * until someone signs in. Set before each automatic trip, so a trip that comes
 * back still signed out shows the button instead of going round again.
 */
export function pauseAutoSignIn(): void {
  window.sessionStorage.setItem(AUTO_SIGN_IN_KEY, PAUSED);
}

/**
 * Make the next automatic trip from this browser tab ask the provider for its
 * account picker. Set when someone signs out or their session times out: the
 * provider usually still knows them and would otherwise sign them straight
 * back in, so signing out would undo itself and an unattended tab would sign
 * itself back in.
 */
export function pickAccountNextTime(): void {
  window.sessionStorage.setItem(AUTO_SIGN_IN_KEY, PICK_ACCOUNT);
}

/**
 * Like pickAccountNextTime, but the trip waits until the person comes back to
 * this tab. Set when the session ends while they may be away: it timed out,
 * or another tab signed out. A sign-in is only valid for a few minutes, so
 * going at once would leave the provider's page to expire before they return.
 */
export function pickAccountWhenBack(): void {
  window.sessionStorage.setItem(AUTO_SIGN_IN_KEY, PICK_ACCOUNT_WHEN_BACK);
}

/** Let the sign-in screen go to the provider by itself again, without asking. */
export function resumeAutoSignIn(): void {
  window.sessionStorage.removeItem(AUTO_SIGN_IN_KEY);
}

export function autoSignInPaused(): boolean {
  return window.sessionStorage.getItem(AUTO_SIGN_IN_KEY) === PAUSED;
}

export function accountPickRequested(): boolean {
  const value = window.sessionStorage.getItem(AUTO_SIGN_IN_KEY);
  return value === PICK_ACCOUNT || value === PICK_ACCOUNT_WHEN_BACK;
}

/** Whether the next trip from this tab waits for the person to come back. */
export function waitsForPersonToReturn(): boolean {
  return window.sessionStorage.getItem(AUTO_SIGN_IN_KEY) === PICK_ACCOUNT_WHEN_BACK;
}

/**
 * How far the pointer must move to count as someone moving the mouse. Browsers
 * also send mouse-move events, at the same position, when the page changes
 * under a pointer nobody is touching.
 */
const RETURN_MOVE_PX = 8;

/**
 * Call BACK once the person is at this tab again: they switch to it or to the
 * browser window, press a key, click, touch, scroll with the wheel, or move
 * the mouse. Returns the way to stop listening.
 */
export function whenPersonReturns(back: () => void): () => void {
  let start: { x: number; y: number } | null = null;
  const onMove = (event: MouseEvent) => {
    if (start === null) {
      start = { x: event.clientX, y: event.clientY };
      return;
    }
    if (Math.hypot(event.clientX - start.x, event.clientY - start.y) >= RETURN_MOVE_PX) back();
  };
  const onVisible = () => {
    if (document.visibilityState === 'visible') back();
  };
  const windowEvents = ['keydown', 'mousedown', 'touchstart', 'wheel', 'focus'] as const;
  for (const name of windowEvents) window.addEventListener(name, back, { passive: true });
  window.addEventListener('mousemove', onMove, { passive: true });
  document.addEventListener('visibilitychange', onVisible);
  return () => {
    for (const name of windowEvents) window.removeEventListener(name, back);
    window.removeEventListener('mousemove', onMove);
    document.removeEventListener('visibilitychange', onVisible);
  };
}

/*
 * When the sign-in callback can't sign someone in, it sends the browser back
 * to the page with a mark at the end of the address's query:
 * - sign_in=failed: it started the sign-in again by itself, once, and could
 *   not finish that one either (it took too long, or another tab started a
 *   newer one);
 * - sign_in=not_allowed: the account's email domain is not one this site
 *   allows (AUTH_ALLOWED_EMAIL_DOMAINS).
 */
export type SignInFailure = 'failed' | 'not_allowed';

const SIGN_IN_MARKS = new Map<string, SignInFailure>([
  ['sign_in=failed', 'failed'],
  ['sign_in=not_allowed', 'not_allowed'],
]);

function queryParts(search: string): string[] {
  return search.replace(/^\?/, '').split('&').filter((part) => part !== '');
}

/** Why a sign-in this page was opened from failed, or null if none did. */
export function signInFailureHere(): SignInFailure | null {
  const mark = queryParts(window.location.search).find((part) => SIGN_IN_MARKS.has(part));
  return mark ? SIGN_IN_MARKS.get(mark) ?? null : null;
}

/**
 * Take the sign-in-failed mark out of the address bar, leaving the rest of the
 * address exactly as it was, and stop this tab going to the provider by itself,
 * so the sign-in screen shows its button.
 */
export function acknowledgeSignInFailure(): void {
  pauseAutoSignIn();
  const rest = queryParts(window.location.search).filter((part) => !SIGN_IN_MARKS.has(part));
  const search = rest.length ? `?${rest.join('&')}` : '';
  window.history.replaceState(
    window.history.state,
    '',
    `${window.location.pathname}${search}${window.location.hash}`,
  );
}
