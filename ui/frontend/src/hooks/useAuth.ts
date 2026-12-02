import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import API_BASE_URL, { API_KEY, USER_MODULE } from '../config';
import type { AuthContextValue, AuthState, AuthUser, LoginCredentials, RegisterData } from '../types/auth';
import {
  holdSignInUntilSignedOut,
  pickAccountNextTime,
  pickAccountWhenBack,
  resumeAutoSignIn,
} from '../utils/oauthSignIn';
import {
  announceSignIn,
  announceSignOut,
  lastActivityInAnyTab,
  listenToOtherTabs,
  recordActivity,
} from '../utils/sessionAcrossTabs';
import { pollOneAtATime } from '../utils/pollOneAtATime';

/**
 * Auth uses httpOnly cookies (set by the backend) — the browser sends the
 * cookie automatically on every request.  No tokens are stored in
 * localStorage, eliminating XSS token-theft risk.
 *
 * `axios.defaults.withCredentials = true` tells axios to include cookies
 * on cross-origin requests.
 */
axios.defaults.withCredentials = true;

/**
 * Request interceptor — attaches API key and CSRF token.
 *
 * API key: sent on every request so the backend can authenticate the UI.
 *
 * CSRF protection — double-submit cookie pattern.
 * The backend sets a non-httpOnly `evidencelab_csrf` cookie.  We read it
 * and echo it back as the `X-CSRF-Token` header on every state-changing
 * request so the backend can verify the two match.
 */
axios.interceptors.request.use((config) => {
  if (API_KEY && config.headers) {
    config.headers['X-API-Key'] = API_KEY;
  }
  const method = (config.method ?? '').toLowerCase();
  if (method !== 'get' && method !== 'head' && method !== 'options') {
    const match = document.cookie.match(/(?:^|;\s*)evidencelab_csrf=([^;]*)/);
    if (match && config.headers) {
      config.headers['X-CSRF-Token'] = decodeURIComponent(match[1]);
    }
  }
  return config;
});

const initialState: AuthState = {
  user: null,
  token: null,
  isLoading: true,
  isAuthenticated: false,
};

export const AuthContext = createContext<AuthContextValue>({
  ...initialState,
  login: async () => {},
  register: async () => {},
  logout: async () => {},
  refreshUser: async () => {},
  sessionExpired: false,
  verificationMessage: null,
  clearVerificationMessage: () => {},
  resetPasswordToken: null,
  clearResetPasswordToken: () => {},
});

/** Hook to access the auth context. */
export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}

/**
 * Session timing defaults — used until the backend's /config/auth-status
 * values arrive. The backend is the source of truth so the sliding-refresh
 * cadence and idle timeout stay aligned with the server token lifetime.
 */
const DEFAULT_TOKEN_LIFETIME_MS = 60 * 60 * 1000; // 1 hour
const DEFAULT_IDLE_TIMEOUT_MS = 60 * 60 * 1000; // 1 hour
/** Floor on the refresh cadence so we never hammer the endpoint. */
const MIN_REFRESH_INTERVAL_MS = 60 * 1000; // 1 minute

/** Events that count as "the user is still active". */
const ACTIVITY_EVENTS = ['mousedown', 'keydown', 'scroll', 'touchstart'] as const;

/** Custom hook that provides auth state management. Use inside AuthProvider. */
export function useAuthState(): AuthContextValue {
  const [state, setState] = useState<AuthState>(initialState);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [verificationMessage, setVerificationMessage] = useState<string | null>(null);
  const [resetPasswordToken, setResetPasswordToken] = useState<string | null>(null);

  // Session timing, sourced from the backend (kept in sync with the server
  // token lifetime). Seeded with defaults until /config/auth-status responds.
  const [sessionConfig, setSessionConfig] = useState({
    tokenLifetimeMs: DEFAULT_TOKEN_LIFETIME_MS,
    idleTimeoutMs: DEFAULT_IDLE_TIMEOUT_MS,
  });

  // Track current auth state for use inside the interceptor closure
  const stateRef = useRef(state);
  useEffect(() => { stateRef.current = state; }, [state]);

  // Timestamp of the user's last interaction in this tab. With the other
  // tabs' (lastActivityInAnyTab), it drives both the sliding refresh and the
  // idle-logout timer, so a tab left alone does not sign out one in use.
  const lastActivityRef = useRef<number>(Date.now());

  // Promise-based coordination: when a 401 is caught, pending requests wait
  // on this promise until the user re-authenticates.
  const authPromiseRef = useRef<{
    promise: Promise<boolean>;
    resolve: (success: boolean) => void;
  } | null>(null);

  const getAuthPromise = useCallback((): Promise<boolean> => {
    if (!authPromiseRef.current) {
      let resolve!: (success: boolean) => void;
      const promise = new Promise<boolean>((r) => { resolve = r; });
      authPromiseRef.current = { promise, resolve };
    }
    return authPromiseRef.current.promise;
  }, []);

  // ---- 401 response interceptor ----------------------------------------
  // Catches 401 errors from data endpoints (not /auth/* or /users/me),
  // marks the session as expired, waits for re-authentication, then retries
  // the original request automatically.
  useEffect(() => {
    const interceptorId = axios.interceptors.response.use(
      (response) => response,
      async (error) => {
        const config = error.config;
        if (!config) return Promise.reject(error);

        const url: string = config.url || '';

        if (
          error.response?.status === 401 &&
          !url.includes('/auth/') &&
          !url.includes('/users/me') &&
          !(config as any)._authRetry
        ) {
          // Prevent infinite retry loops
          (config as any)._authRetry = true;

          // Only show "session expired" if user was previously authenticated
          // (not on initial visit before first login)
          if (stateRef.current.isAuthenticated) {
            pickAccountWhenBack();
            setSessionExpired(true);
          }
          setState({
            user: null,
            token: null,
            isLoading: false,
            isAuthenticated: false,
          });

          // Wait for the user to re-authenticate via the login modal
          const success = await getAuthPromise();
          if (success) {
            // Cookie is now valid — retry the original request
            return axios(config);
          }
        }

        return Promise.reject(error);
      }
    );

    return () => {
      axios.interceptors.response.eject(interceptorId);
    };
  }, [getAuthPromise]);

  // ---- Idle logout ----------------------------------------------------
  // After `idleTimeoutMs` with no user interaction in any of the browser's
  // tabs, expire the session and show the login modal.  The server-side
  // cookie is also cleared (best-effort), and the other tabs are told, so
  // they show the login modal too.  Active users never reach this — the
  // sliding-refresh effect below keeps their token fresh.
  useEffect(() => {
    if (!USER_MODULE || !state.isAuthenticated) return;

    let timeoutId: ReturnType<typeof setTimeout>;

    const handleTimeout = async () => {
      // The only sign-in provider would sign them straight back in, and the
      // person may be away: the trip to it asks for the account picker and
      // waits until they are back. Set first: the login modal reads it.
      pickAccountWhenBack();
      // End the client session first — expiring the UI must not wait on (or
      // be blocked by) the network.
      setSessionExpired(true);
      setState({
        user: null,
        token: null,
        isLoading: false,
        isAuthenticated: false,
      });
      announceSignOut('timeout');
      // Clear the server-side cookie (best-effort — may already be expired)
      const request = axios.post(`${API_BASE_URL}/auth/cookie-login/logout`, undefined, {
        timeout: 10000,
      });
      holdSignInUntilSignedOut(request);
      try {
        await request;
      } catch {
        // Ignore — cookie may have already expired or the network may be down
      }
    };

    // When the timer fires, someone may have been active in another tab since:
    // then it waits for the rest of the idle time from that activity.
    const checkIdle = () => {
      const idleFor = Date.now() - lastActivityInAnyTab(lastActivityRef.current);
      if (idleFor >= sessionConfig.idleTimeoutMs) {
        handleTimeout();
        return;
      }
      timeoutId = setTimeout(checkIdle, sessionConfig.idleTimeoutMs - idleFor);
    };

    const startClock = () => {
      clearTimeout(timeoutId);
      timeoutId = setTimeout(checkIdle, sessionConfig.idleTimeoutMs);
    };

    const resetTimer = () => {
      lastActivityRef.current = Date.now();
      recordActivity(lastActivityRef.current);
      startClock();
    };

    for (const evt of ACTIVITY_EVENTS) {
      window.addEventListener(evt, resetTimer, { passive: true });
    }
    // Start the clock. Loading the page is not activity the other tabs count.
    lastActivityRef.current = Date.now();
    startClock();

    return () => {
      clearTimeout(timeoutId);
      for (const evt of ACTIVITY_EVENTS) {
        window.removeEventListener(evt, resetTimer);
      }
    };
  }, [state.isAuthenticated, sessionConfig.idleTimeoutMs]);

  // ---- Sliding-session refresh ----------------------------------------
  // While authenticated, periodically re-issue the auth cookie so an active
  // user's token never expires mid-session.  Three things keep this robust:
  //   1. Refresh once on mount — a page opened with a still-valid but aging
  //      cookie (reopened tab, back-navigation) is re-slid immediately instead
  //      of being left to expire before the first interval fires.
  //   2. Refresh at a quarter of the token lifetime, so there are two refresh
  //      opportunities before expiry — one skipped tick never loses the session.
  //   3. Skip a refresh only when the user is genuinely idle (no activity within
  //      the whole idle-timeout window), NOT merely quiet for one interval — so
  //      an active user who is reading (no clicks/scroll) still stays logged in.
  useEffect(() => {
    if (!USER_MODULE || !state.isAuthenticated) return;

    const intervalMs = Math.max(
      MIN_REFRESH_INTERVAL_MS,
      Math.floor(sessionConfig.tokenLifetimeMs / 4)
    );

    const tick = async () => {
      // Skip only when the session has gone fully idle — the idle-logout effect
      // above owns ending it.  Otherwise keep the cookie fresh.
      if (
        Date.now() - lastActivityInAnyTab(lastActivityRef.current) >=
        sessionConfig.idleTimeoutMs
      ) {
        return;
      }
      try {
        await axios.post(`${API_BASE_URL}/auth/refresh`);
      } catch {
        // Refresh failed (e.g. session already expired) — the 401 interceptor
        // and idle-logout effect handle ending the session.
      }
    };

    tick(); // re-slide immediately; don't wait a full interval to start
    // In a hidden tab too: the session must outlast a look at another window.
    return pollOneAtATime(tick, intervalMs, { whileHidden: true });
  }, [
    state.isAuthenticated,
    sessionConfig.tokenLifetimeMs,
    sessionConfig.idleTimeoutMs,
  ]);

  const clearVerificationMessage = useCallback(() => {
    setVerificationMessage(null);
  }, []);

  const clearResetPasswordToken = useCallback(() => {
    setResetPasswordToken(null);
  }, []);

  // Whether the session cookie is valid. When it is, the other tabs are told,
  // so a tab waiting at the login modal comes back by itself.
  const checkSession = useCallback(async (): Promise<boolean> => {
    try {
      const resp = await axios.get<AuthUser>(`${API_BASE_URL}/users/me`);
      setState({ user: resp.data, token: null, isLoading: false, isAuthenticated: true });
      resumeAutoSignIn();
      announceSignIn();
      return true;
    } catch {
      // No valid session cookie — user is not logged in
      setState({ user: null, token: null, isLoading: false, isAuthenticated: false });
      return false;
    }
  }, []);

  const refreshUser = useCallback(async () => {
    await checkSession();
  }, [checkSession]);

  // ---- Other tabs -----------------------------------------------------
  // The browser's tabs share one session cookie. When another tab signs out,
  // this one shows the login modal at once instead of the person's data;
  // its trip to the provider waits until they are back (pickAccountWhenBack).
  // When another tab signs in, this one checks the cookie and comes back.
  useEffect(() => {
    if (!USER_MODULE) return undefined;
    return listenToOtherTabs({
      onSignedOut: (reason) => {
        if (!stateRef.current.isAuthenticated) return;
        pickAccountWhenBack();
        setSessionExpired(reason === 'timeout');
        setState({ user: null, token: null, isLoading: false, isAuthenticated: false });
        if (reason === 'sign-out' && authPromiseRef.current) {
          authPromiseRef.current.resolve(false);
          authPromiseRef.current = null;
        }
      },
      onSignedIn: async () => {
        if (stateRef.current.isAuthenticated) return;
        if (!(await checkSession())) return;
        setSessionExpired(false);
        if (authPromiseRef.current) {
          authPromiseRef.current.resolve(true);
          authPromiseRef.current = null;
        }
      },
    });
  }, [checkSession]);

  // Check auth status on mount
  useEffect(() => {
    refreshUser();
  }, [refreshUser]);

  // Load session timing from the backend so the refresh cadence and idle
  // timeout match the server token lifetime. Keeps defaults if unavailable.
  useEffect(() => {
    let cancelled = false;
    axios
      .get<{ token_lifetime_seconds?: number; session_idle_timeout_seconds?: number }>(
        `${API_BASE_URL}/config/auth-status`
      )
      .then((res) => {
        if (cancelled) return;
        const lifetime = Number(res.data?.token_lifetime_seconds);
        const idle = Number(res.data?.session_idle_timeout_seconds);
        setSessionConfig({
          tokenLifetimeMs:
            lifetime > 0 ? lifetime * 1000 : DEFAULT_TOKEN_LIFETIME_MS,
          idleTimeoutMs: idle > 0 ? idle * 1000 : DEFAULT_IDLE_TIMEOUT_MS,
        });
      })
      .catch(() => {
        // Keep defaults — timing config is best-effort.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Handle ?verify=TOKEN from email verification links
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get('verify');
    if (!token) return;

    // Clean the URL immediately so a refresh won't re-verify
    params.delete('verify');
    const clean = params.toString();
    const newUrl = window.location.pathname + (clean ? `?${clean}` : '');
    window.history.replaceState({}, '', newUrl);

    (async () => {
      try {
        await axios.post(`${API_BASE_URL}/auth/verify`, { token });
        setVerificationMessage(
          'Your email has been verified! You can now sign in.'
        );
      } catch (err: any) {
        const detail = err.response?.data?.detail ?? '';
        const detailNorm =
          typeof detail === 'string' ? detail.toLowerCase() : '';
        if (detailNorm.includes('already_verified') ||
            detailNorm.includes('already verified')) {
          setVerificationMessage(
            'Your account has already been verified. You can sign in.'
          );
        } else {
          setVerificationMessage(
            'Email verification failed. The link may have expired.'
          );
        }
      }
    })();
  }, []);

  // Handle ?reset-password=TOKEN from password reset email links
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get('reset-password');
    if (!token) return;

    // Clean the URL so a refresh won't re-trigger
    params.delete('reset-password');
    const clean = params.toString();
    const newUrl = window.location.pathname + (clean ? `?${clean}` : '');
    window.history.replaceState({}, '', newUrl);

    setResetPasswordToken(token);
  }, []);

  const login = useCallback(async (credentials: LoginCredentials) => {
    const form = new URLSearchParams();
    form.append('username', credentials.username);
    form.append('password', credentials.password);

    // Cookie-based login — the backend sets an httpOnly cookie in the response
    await axios.post(
      `${API_BASE_URL}/auth/cookie-login/login`,
      form,
      { headers: { 'Content-Type': 'application/x-www-form-urlencoded' } }
    );

    // Fetch full user profile (cookie is now set)
    const userResp = await axios.get<AuthUser>(`${API_BASE_URL}/users/me`);
    setState({ user: userResp.data, token: null, isLoading: false, isAuthenticated: true });
    resumeAutoSignIn();
    announceSignIn();

    // Clear session expired state
    setSessionExpired(false);

    // Resolve any pending 401 retries so intercepted requests are replayed
    if (authPromiseRef.current) {
      authPromiseRef.current.resolve(true);
      authPromiseRef.current = null;
    }
  }, []);

  const register = useCallback(async (data: RegisterData) => {
    await axios.post(`${API_BASE_URL}/auth/register`, data);
  }, []);

  const logout = useCallback(async () => {
    // Sign the user out of the UI immediately — logout must never depend on
    // the network or on the session still being valid. A hung request (e.g.
    // after a VPN drop, where axios has no timeout) previously left the click
    // doing nothing at all.
    setState({ user: null, token: null, isLoading: false, isAuthenticated: false });
    setSessionExpired(false);
    // Where one provider is the only way in, the sign-in screen goes to its
    // account picker: going to it plainly would sign them in again at once.
    pickAccountNextTime();
    // Every tab shares the session: the others show the login modal too.
    announceSignOut('sign-out');

    // Reject any pending 401 retries — user chose to log out
    if (authPromiseRef.current) {
      authPromiseRef.current.resolve(false);
      authPromiseRef.current = null;
    }

    // Best-effort: ask the backend to clear the httpOnly auth cookie. The
    // endpoint requires no authentication, so this also clears stale or
    // invalid cookies. Time-boxed so a dead connection can't hang the call.
    // The trip to the provider waits for it: leaving the page would cancel it.
    const request = axios.post(`${API_BASE_URL}/auth/cookie-login/logout`, undefined, {
      timeout: 10000,
    });
    holdSignInUntilSignedOut(request);
    try {
      await request;
    } catch {
      // Network failure or timeout — the client is already signed out; the
      // cookie (if any) lapses on its own at token expiry.
    }
  }, []);

  return {
    ...state,
    login,
    register,
    logout,
    refreshUser,
    sessionExpired,
    verificationMessage,
    clearVerificationMessage,
    resetPasswordToken,
    clearResetPasswordToken,
  };
}

export default useAuth;
