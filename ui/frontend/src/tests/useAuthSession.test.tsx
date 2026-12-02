/**
 * Tests for auth session management:
 * - 401 response interceptor (retry queue, session expired state)
 * - Inactivity timeout
 * - login/logout session state transitions
 */
import React from 'react';
import { render, screen, act } from '@testing-library/react';
import axios from 'axios';

/* ------------------------------------------------------------------ */
/*  Mocks                                                              */
/* ------------------------------------------------------------------ */

// Capture interceptor handlers so we can invoke them in tests.
let responseSuccessHandler: (r: any) => any;
let responseErrorHandler: (e: any) => any;

jest.mock('axios', () => {
  const actualAxios = jest.requireActual('axios');
  const mockAxios: any = jest.fn((config: any) => Promise.resolve({ data: {} }));
  mockAxios.get = jest.fn(() => Promise.resolve({ data: {} }));
  mockAxios.post = jest.fn(() => Promise.resolve({ data: {} }));
  mockAxios.defaults = { withCredentials: false };
  mockAxios.interceptors = {
    request: { use: jest.fn() },
    response: {
      use: jest.fn(),
      eject: jest.fn(),
    },
  };
  mockAxios.isCancel = actualAxios.isCancel;
  mockAxios.CancelToken = actualAxios.CancelToken;
  return {
    __esModule: true,
    default: mockAxios,
  };
});

// Enable the user module so inactivity-timeout logic is reachable.
jest.mock('../config', () => ({
  __esModule: true,
  default: '/api',
  USER_MODULE: true,
  USER_MODULE_MODE: 'on_active',
  APP_BASE_PATH: '',
  PDF_SEMANTIC_HIGHLIGHTS: false,
  SEARCH_SEMANTIC_HIGHLIGHTS: false,
  SEMANTIC_HIGHLIGHT_THRESHOLD: 0.4,
  AI_SUMMARY_ON: false,
  SEARCH_RESULTS_PAGE_SIZE: '50',
  HEATMAP_CELL_LIMIT: '1000',
  USER_FEEDBACK: false,
  GA_MEASUREMENT_ID: undefined,
}));

// Must import AFTER mocking axios
import { useAuthState, AuthContext } from '../hooks/useAuth';
import {
  accountPickRequested,
  autoSignInPaused,
  pauseAutoSignIn,
  startOAuthSignIn,
  waitsForPersonToReturn,
} from '../utils/oauthSignIn';
import { announceSignIn, announceSignOut, recordActivity } from '../utils/sessionAcrossTabs';
import type { AuthContextValue } from '../types/auth';

/* ------------------------------------------------------------------ */
/*  Helpers                                                            */
/* ------------------------------------------------------------------ */

// Every tab of a browser shares localStorage; each test starts with none of
// another test's activity or announcements.
beforeEach(() => window.localStorage.clear());

let latestAuth: AuthContextValue;

const AuthTestHarness: React.FC = () => {
  const auth = useAuthState();
  latestAuth = auth;
  return (
    <AuthContext.Provider value={auth}>
      <div data-testid="authenticated">{String(auth.isAuthenticated)}</div>
      <div data-testid="session-expired">{String(auth.sessionExpired)}</div>
      <div data-testid="loading">{String(auth.isLoading)}</div>
    </AuthContext.Provider>
  );
};

const mockUser = {
  id: '1', email: 'a@b.com', first_name: null, last_name: null, display_name: null,
  is_active: true, is_verified: true, is_superuser: false,
  created_at: null, updated_at: null,
};

/** A data endpoint, whose 401 the interceptor handles. */
const DATA_ENDPOINT = '/api/search';

/** Flush all pending promises and state updates. */
const flushPromises = () => act(async () => {});

/**
 * Re-apply the mock implementation for axios.interceptors.response.use
 * so it captures the handlers registered by useAuthState's useEffect.
 * Must be called in every beforeEach because jest.clearAllMocks()
 * removes implementations set inside jest.mock() factories.
 */
function setupInterceptorMock() {
  (axios.interceptors.response.use as jest.Mock).mockImplementation(
    (success: any, error: any) => {
      responseSuccessHandler = success;
      responseErrorHandler = error;
      return 42; // interceptor id
    }
  );
}

/* ------------------------------------------------------------------ */
/*  Tests — 401 interceptor                                            */
/* ------------------------------------------------------------------ */

describe('useAuthState — 401 interceptor', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    setupInterceptorMock();
    // Restore default mock implementations cleared by clearAllMocks
    (axios.get as jest.Mock).mockResolvedValue({ data: {} });
    (axios.post as jest.Mock).mockResolvedValue({ data: {} });
  });

  it('registers a response interceptor on mount', async () => {
    render(<AuthTestHarness />);
    await flushPromises();
    expect(axios.interceptors.response.use).toHaveBeenCalledWith(
      expect.any(Function),
      expect.any(Function),
    );
  });

  it('ejects the interceptor on unmount', async () => {
    const { unmount } = render(<AuthTestHarness />);
    await flushPromises();
    unmount();
    expect(axios.interceptors.response.eject).toHaveBeenCalledWith(42);
  });

  it('passes through successful responses', async () => {
    render(<AuthTestHarness />);
    await flushPromises();
    const mockResponse = { data: { ok: true }, status: 200 };
    expect(responseSuccessHandler(mockResponse)).toBe(mockResponse);
  });

  it('rejects non-401 errors normally', async () => {
    render(<AuthTestHarness />);
    await flushPromises();
    const error = {
      config: { url: DATA_ENDPOINT },
      response: { status: 500 },
    };
    await expect(responseErrorHandler(error)).rejects.toBe(error);
  });

  it('rejects 401 from /auth/ endpoints without intercepting', async () => {
    render(<AuthTestHarness />);
    await flushPromises();
    const error = {
      config: { url: '/api/auth/cookie-login/login' },
      response: { status: 401 },
    };
    await expect(responseErrorHandler(error)).rejects.toBe(error);
  });

  it('rejects 401 from /users/me without intercepting', async () => {
    render(<AuthTestHarness />);
    await flushPromises();
    const error = {
      config: { url: '/api/users/me' },
      response: { status: 401 },
    };
    await expect(responseErrorHandler(error)).rejects.toBe(error);
  });

  it('does not set sessionExpired for unauthenticated users (first visit)', async () => {
    // Start unauthenticated — refreshUser call on mount should fail
    (axios.get as jest.Mock).mockRejectedValueOnce(new Error('Not authenticated'));

    render(<AuthTestHarness />);
    await flushPromises();

    // Simulate a 401 on a data endpoint while user has not yet logged in
    const error = {
      config: { url: '/api/config/datasources' },
      response: { status: 401 },
    };
    const interceptPromise = responseErrorHandler(error);

    // Allow login to succeed (re-mock axios.get for the /users/me call inside login)
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });

    // Resolve the auth promise via login
    await act(async () => {
      await latestAuth.login({ username: 'test@test.com', password: 'pass1234' }); // pragma: allowlist secret
    });
    try { await interceptPromise; } catch { /* retry may fail in test env */ }

    // sessionExpired should remain false — user wasn't previously authenticated
    expect(screen.getByTestId('session-expired').textContent).toBe('false');
  });

  it('sets _authRetry flag to prevent infinite retry loops', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    const config = { url: '/api/config/datasources' };
    const error = { config, response: { status: 401 } };
    const interceptPromise = responseErrorHandler(error);

    expect((config as any)._authRetry).toBe(true);

    // Clean up: resolve auth promise
    await act(async () => {
      await latestAuth.login({ username: 'test@test.com', password: 'pass1234' }); // pragma: allowlist secret
    });
    try { await interceptPromise; } catch { /* ok */ }
  });

  it('does not retry if _authRetry is already set', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    const error = {
      config: { url: DATA_ENDPOINT, _authRetry: true },
      response: { status: 401 },
    };

    // Should reject immediately without waiting for auth
    await expect(responseErrorHandler(error)).rejects.toBe(error);
  });

  it('rejects errors with no config', async () => {
    render(<AuthTestHarness />);
    await flushPromises();
    const error = { response: { status: 401 } };
    await expect(responseErrorHandler(error)).rejects.toBe(error);
  });
});

/* ------------------------------------------------------------------ */
/*  Tests — Inactivity timeout                                         */
/* ------------------------------------------------------------------ */

describe('useAuthState — inactivity timeout', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    setupInterceptorMock();
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });
    (axios.post as jest.Mock).mockResolvedValue({ data: {} });
  });

  it('does not expire session before 1 hour', async () => {
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('true');

    // Advance 59 minutes
    act(() => { jest.advanceTimersByTime(59 * 60 * 1000); });

    expect(screen.getByTestId('authenticated').textContent).toBe('true');
    expect(screen.getByTestId('session-expired').textContent).toBe('false');
    jest.useRealTimers();
  });

  it('expires session after 1 hour of inactivity', async () => {
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('true');

    // Advance past the 1-hour mark
    await act(async () => { jest.advanceTimersByTime(60 * 60 * 1000 + 100); });

    expect(screen.getByTestId('authenticated').textContent).toBe('false');
    expect(screen.getByTestId('session-expired').textContent).toBe('true');
    jest.useRealTimers();
  });

  it('resets the inactivity timer on user activity', async () => {
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('true');

    // Advance 50 minutes
    act(() => { jest.advanceTimersByTime(50 * 60 * 1000); });

    // Simulate user activity — resets the timer
    act(() => { window.dispatchEvent(new MouseEvent('mousedown')); });

    // Advance another 50 minutes (100 min total, but 50 since last activity)
    act(() => { jest.advanceTimersByTime(50 * 60 * 1000); });

    // Should STILL be authenticated — timer was reset
    expect(screen.getByTestId('authenticated').textContent).toBe('true');
    expect(screen.getByTestId('session-expired').textContent).toBe('false');
    jest.useRealTimers();
  });

  it('calls logout endpoint on timeout', async () => {
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('true');

    (axios.post as jest.Mock).mockClear();

    await act(async () => { jest.advanceTimersByTime(60 * 60 * 1000 + 100); });

    expect(axios.post).toHaveBeenCalledWith(
      expect.stringContaining('/auth/cookie-login/logout'),
      undefined,
      expect.objectContaining({ timeout: expect.any(Number) }),
    );
    jest.useRealTimers();
  });

  it('expires the session immediately even when the logout request hangs', async () => {
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('true');

    // Simulate a dead connection (e.g. after a VPN drop): the logout POST
    // never settles. The session must still end.
    (axios.post as jest.Mock).mockImplementation(() => new Promise(() => {}));

    await act(async () => { jest.advanceTimersByTime(60 * 60 * 1000 + 100); });

    expect(screen.getByTestId('authenticated').textContent).toBe('false');
    expect(screen.getByTestId('session-expired').textContent).toBe('true');
    jest.useRealTimers();
  });
});

/* ------------------------------------------------------------------ */
/*  Tests — sliding-session refresh                                    */
/* ------------------------------------------------------------------ */

describe('useAuthState — sliding-session refresh', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    setupInterceptorMock();
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });
    (axios.post as jest.Mock).mockResolvedValue({ data: {} });
  });

  it('refreshes immediately on mount to re-slide an aging cookie', async () => {
    // A page opened with a still-valid but aging cookie must re-slide right
    // away, not wait a full interval (during which it could expire).
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('true');
    expect(axios.post).toHaveBeenCalledWith(
      expect.stringContaining('/auth/refresh'),
    );
  });

  it('keeps refreshing an active session across refresh intervals', async () => {
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('true');
    (axios.post as jest.Mock).mockClear();

    // Cross one refresh interval (a quarter of the 1h default lifetime = 15m).
    act(() => { window.dispatchEvent(new MouseEvent('mousedown')); });
    await act(async () => { jest.advanceTimersByTime(16 * 60 * 1000); });

    expect(axios.post).toHaveBeenCalledWith(
      expect.stringContaining('/auth/refresh'),
    );
    jest.useRealTimers();
  });

  it('refreshes a quiet-but-not-idle session (reading, no clicks)', async () => {
    // Regression: a user reading without mouse/keyboard/scroll activity for
    // longer than one refresh interval must still have their token refreshed,
    // as long as they are within the idle-timeout window.
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('true');
    (axios.post as jest.Mock).mockClear();

    // No activity, but still inside the 1h idle window — advance two intervals.
    await act(async () => { jest.advanceTimersByTime(31 * 60 * 1000); });

    const refreshCalls = (axios.post as jest.Mock).mock.calls.filter(
      ([url]) => typeof url === 'string' && url.includes('/auth/refresh'),
    );
    expect(refreshCalls.length).toBeGreaterThan(0);
    jest.useRealTimers();
  });

  it('stops refreshing once the session goes idle-expired', async () => {
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    // No activity: idle-logout fires at the 1h idle timeout, ending the session.
    await act(async () => { jest.advanceTimersByTime(60 * 60 * 1000 + 100); });
    expect(screen.getByTestId('authenticated').textContent).toBe('false');
    (axios.post as jest.Mock).mockClear();

    await act(async () => { jest.advanceTimersByTime(30 * 60 * 1000); });

    const refreshCalls = (axios.post as jest.Mock).mock.calls.filter(
      ([url]) => typeof url === 'string' && url.includes('/auth/refresh'),
    );
    expect(refreshCalls).toHaveLength(0);
    jest.useRealTimers();
  });
});

/* ------------------------------------------------------------------ */
/*  Tests — login/logout session state                                 */
/* ------------------------------------------------------------------ */

describe('useAuthState — login/logout session state', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    setupInterceptorMock();
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });
    (axios.post as jest.Mock).mockResolvedValue({ data: {} });
  });

  it('clears sessionExpired on login', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    await act(async () => {
      await latestAuth.login({ username: 'test@test.com', password: 'pass1234' }); // pragma: allowlist secret
    });

    expect(screen.getByTestId('session-expired').textContent).toBe('false');
    expect(screen.getByTestId('authenticated').textContent).toBe('true');
  });

  it('clears sessionExpired on logout', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    await act(async () => {
      await latestAuth.login({ username: 'test@test.com', password: 'pass1234' }); // pragma: allowlist secret
    });
    await act(async () => {
      await latestAuth.logout();
    });

    expect(screen.getByTestId('session-expired').textContent).toBe('false');
    expect(screen.getByTestId('authenticated').textContent).toBe('false');
  });

  it('signs out immediately even when the logout request hangs', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    await act(async () => {
      await latestAuth.login({ username: 'test@test.com', password: 'pass1234' }); // pragma: allowlist secret
    });
    expect(screen.getByTestId('authenticated').textContent).toBe('true');

    // Simulate a dead connection (e.g. after a VPN drop): the logout POST
    // never settles. Clicking Sign Out must still sign the user out.
    (axios.post as jest.Mock).mockImplementation(() => new Promise(() => {}));

    act(() => {
      latestAuth.logout();
    });

    expect(screen.getByTestId('authenticated').textContent).toBe('false');
    expect(screen.getByTestId('session-expired').textContent).toBe('false');
  });

  it('sends the logout request with a timeout so it cannot hang forever', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    (axios.post as jest.Mock).mockClear();
    await act(async () => {
      await latestAuth.logout();
    });

    expect(axios.post).toHaveBeenCalledWith(
      expect.stringContaining('/auth/cookie-login/logout'),
      undefined,
      expect.objectContaining({ timeout: expect.any(Number) }),
    );
  });
});

/* ------------------------------------------------------------------ */
/*  Tests — going straight to a single sign-in provider                */
/* ------------------------------------------------------------------ */

describe('useAuthState — automatic sign-in after signing out', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    setupInterceptorMock();
    window.sessionStorage.clear();
    (axios.post as jest.Mock).mockResolvedValue({ data: {} });
  });

  it('asks for the account picker on sign-out so the provider does not sign them straight back in', async () => {
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });
    render(<AuthTestHarness />);
    await flushPromises();

    await act(async () => {
      await latestAuth.logout();
    });

    expect(accountPickRequested()).toBe(true);
    expect(autoSignInPaused()).toBe(false);
    expect(waitsForPersonToReturn()).toBe(false);
  });

  it('asks for the account picker when the session times out', async () => {
    jest.useFakeTimers();
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });
    render(<AuthTestHarness />);
    await flushPromises();

    await act(async () => { jest.advanceTimersByTime(60 * 60 * 1000 + 100); });

    expect(latestAuth.sessionExpired).toBe(true);
    expect(accountPickRequested()).toBe(true);
    expect(waitsForPersonToReturn()).toBe(true);
    jest.useRealTimers();
  });

  it('asks for the account picker when a signed-in session is refused', async () => {
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });
    render(<AuthTestHarness />);
    await flushPromises();
    expect(latestAuth.isAuthenticated).toBe(true);

    act(() => {
      responseErrorHandler({ config: { url: DATA_ENDPOINT }, response: { status: 401 } });
    });

    expect(latestAuth.sessionExpired).toBe(true);
    expect(accountPickRequested()).toBe(true);
    expect(waitsForPersonToReturn()).toBe(true);
  });

  it('holds a trip to the provider until the sign-out request has finished', async () => {
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });
    let finishSignOut: (value: unknown) => void = () => {};
    (axios.post as jest.Mock).mockImplementation(
      () => new Promise((resolve) => { finishSignOut = resolve; }),
    );
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: () => Promise.resolve({
        authorization_url: 'https://login.microsoftonline.com/common/oauth2/v2.0/authorize',
      }),
    }) as unknown as typeof fetch;
    render(<AuthTestHarness />);
    await flushPromises();

    act(() => { latestAuth.logout(); });
    const trip = startOAuthSignIn('microsoft', { pickAccount: true });
    await flushPromises();
    expect(global.fetch).not.toHaveBeenCalled();

    await act(async () => { finishSignOut({ data: {} }); });
    await trip.catch(() => undefined);
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it('resumes it once a page load finds the user signed in', async () => {
    pauseAutoSignIn();
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('true');
    expect(autoSignInPaused()).toBe(false);
  });

  it('stays paused when a page load finds no session', async () => {
    pauseAutoSignIn();
    (axios.get as jest.Mock).mockRejectedValue({ response: { status: 401 } });
    render(<AuthTestHarness />);
    await flushPromises();

    expect(screen.getByTestId('authenticated').textContent).toBe('false');
    expect(autoSignInPaused()).toBe(true);
  });
});

/* ------------------------------------------------------------------ */
/*  Tests — the browser's other tabs                                   */
/* ------------------------------------------------------------------ */

/** What another tab's write looks like to this tab: a "storage" event. */
const fromAnotherTab = (key: string) =>
  act(() => {
    window.dispatchEvent(
      new StorageEvent('storage', { key, newValue: window.localStorage.getItem(key) }),
    );
  });

const signedOutRecord = () =>
  JSON.parse(window.localStorage.getItem('evidencelab_signed_out') ?? 'null');

describe('useAuthState — the browser\'s other tabs', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    setupInterceptorMock();
    window.sessionStorage.clear();
    window.localStorage.clear();
    (axios.get as jest.Mock).mockResolvedValue({ data: mockUser });
    (axios.post as jest.Mock).mockResolvedValue({ data: {} });
  });

  it('does not time out while the person is active in another tab', async () => {
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    act(() => { jest.advanceTimersByTime(50 * 60 * 1000); });
    recordActivity(Date.now());
    await act(async () => { jest.advanceTimersByTime(15 * 60 * 1000); });

    expect(screen.getByTestId('authenticated').textContent).toBe('true');
    expect(axios.post).not.toHaveBeenCalledWith(
      expect.stringContaining('/auth/cookie-login/logout'),
      undefined,
      expect.anything(),
    );

    // An hour after that activity, with none since in any tab, it times out.
    await act(async () => { jest.advanceTimersByTime(45 * 60 * 1000 + 100); });
    expect(screen.getByTestId('authenticated').textContent).toBe('false');
    expect(screen.getByTestId('session-expired').textContent).toBe('true');
    jest.useRealTimers();
  });

  it('records activity in this tab for the other tabs', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    act(() => { window.dispatchEvent(new MouseEvent('mousedown')); });

    expect(Number(window.localStorage.getItem('evidencelab_last_activity'))).toBeGreaterThan(0);
  });

  it('tells the other tabs when its session times out', async () => {
    jest.useFakeTimers();
    render(<AuthTestHarness />);
    await flushPromises();

    await act(async () => { jest.advanceTimersByTime(60 * 60 * 1000 + 100); });

    expect(signedOutRecord()).toEqual(expect.objectContaining({ reason: 'timeout' }));
    jest.useRealTimers();
  });

  it('tells the other tabs when someone signs out', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    await act(async () => { await latestAuth.logout(); });

    expect(signedOutRecord()).toEqual(expect.objectContaining({ reason: 'sign-out' }));
  });

  it('shows the login modal at once when another tab signs out, and waits for the person', async () => {
    render(<AuthTestHarness />);
    await flushPromises();
    expect(latestAuth.isAuthenticated).toBe(true);
    (axios.post as jest.Mock).mockClear();

    announceSignOut('sign-out');
    fromAnotherTab('evidencelab_signed_out');

    expect(latestAuth.isAuthenticated).toBe(false);
    expect(latestAuth.sessionExpired).toBe(false);
    expect(waitsForPersonToReturn()).toBe(true);
    expect(axios.post).not.toHaveBeenCalled();
  });

  it('says the session expired when another tab timed out', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    announceSignOut('timeout');
    fromAnotherTab('evidencelab_signed_out');

    expect(latestAuth.isAuthenticated).toBe(false);
    expect(latestAuth.sessionExpired).toBe(true);
  });

  it('comes back by itself when another tab signs in', async () => {
    (axios.get as jest.Mock).mockRejectedValueOnce({ response: { status: 401 } });
    render(<AuthTestHarness />);
    await flushPromises();
    expect(latestAuth.isAuthenticated).toBe(false);

    announceSignIn();
    fromAnotherTab('evidencelab_signed_in');
    await flushPromises();

    expect(latestAuth.isAuthenticated).toBe(true);
    expect(latestAuth.sessionExpired).toBe(false);
  });

  it('tells the other tabs when a page load finds the person signed in', async () => {
    render(<AuthTestHarness />);
    await flushPromises();

    expect(window.localStorage.getItem('evidencelab_signed_in')).not.toBeNull();
  });

  it('does not tell them when a page load finds no session', async () => {
    (axios.get as jest.Mock).mockRejectedValue({ response: { status: 401 } });
    render(<AuthTestHarness />);
    await flushPromises();

    expect(window.localStorage.getItem('evidencelab_signed_in')).toBeNull();
  });
});
