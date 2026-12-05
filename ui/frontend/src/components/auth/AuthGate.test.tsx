import type { Mock, Mocked } from 'vitest';
import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import axios from 'axios';
import { AuthGate } from './AuthGate';
import { AuthContext } from '../../hooks/useAuth';
import { SIGN_IN_FAILED_MESSAGE, SIGN_IN_NOT_ALLOWED_MESSAGE } from './LoginModal';
import {
  autoSignInPaused,
  pauseAutoSignIn,
  pickAccountNextTime,
  pickAccountWhenBack,
} from '../../utils/oauthSignIn';
import type { AuthContextValue } from '../../types/auth';

// Vitest moves these above the imports.
vi.mock('axios');
vi.mock('../../config', () => ({
  __esModule: true,
  default: '/api',
  API_KEY: '',
  USER_MODULE: true,
  USER_MODULE_MODE: 'on_active',
}));

const PROVIDER_PAGE =
  'https://login.microsoftonline.com/common/oauth2/v2.0/authorize?client_id=test-client';

const mockedAxios = axios as Mocked<typeof axios>;

const signedOut = (overrides: Partial<AuthContextValue> = {}): AuthContextValue => ({
  user: null,
  token: null,
  isLoading: false,
  isAuthenticated: false,
  login: vi.fn(),
  register: vi.fn(),
  logout: vi.fn(),
  refreshUser: vi.fn(),
  sessionExpired: false,
  verificationMessage: null,
  clearVerificationMessage: vi.fn(),
  resetPasswordToken: null,
  clearResetPasswordToken: vi.fn(),
  ...overrides,
});

const renderGate = (auth: AuthContextValue) =>
  render(
    <AuthContext.Provider value={auth}>
      <AuthGate>
        <div>the app</div>
      </AuthGate>
    </AuthContext.Provider>,
  );

const PROMPT_SELECT_ACCOUNT = '&prompt=select_account';

describe('AuthGate with Microsoft as the only way to sign in', () => {
  const originalLocation = window.location;
  let assignedHref = '';

  const setSearch = (search: string) => {
    (window.location as unknown as { search: string }).search = search;
  };

  beforeEach(() => {
    assignedHref = '';
    window.sessionStorage.clear();
    delete (window as unknown as { location?: Location }).location;
    (window as unknown as { location: Partial<Location> }).location = {
      pathname: '/',
      search: '',
      hash: '',
      get href() {
        return assignedHref;
      },
      set href(value: string) {
        assignedHref = value;
      },
    } as Location;
    mockedAxios.get.mockResolvedValue({
      data: {
        email_login_disabled: true,
        google_oauth_enabled: false,
        microsoft_oauth_enabled: true,
      },
    });
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ authorization_url: PROVIDER_PAGE }),
    }) as unknown as typeof fetch;
  });

  afterEach(() => {
    (window as unknown as { location: Location }).location = originalLocation;
  });

  const authorizeUrl = () => (global.fetch as Mock).mock.calls[0][0] as string;

  it('goes straight to Microsoft for someone who is not signed in', async () => {
    renderGate(signedOut());

    await waitFor(() => expect(assignedHref).toBe(PROVIDER_PAGE));
    expect(authorizeUrl()).not.toContain('prompt=');
    expect(screen.queryByText('the app')).not.toBeInTheDocument();
  });

  it('shows nothing, not the app, while it checks whether someone is signed in', () => {
    const { container } = renderGate(signedOut({ isLoading: true }));

    expect(container).toBeEmptyDOMElement();
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('waits for the person after a session times out, then goes to Microsoft\'s account picker', async () => {
    pickAccountWhenBack();
    renderGate(signedOut({ sessionExpired: true }));

    expect(await screen.findByText(/Your session has expired/)).toBeInTheDocument();
    expect(screen.getByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();

    fireEvent.keyDown(window);

    await waitFor(() => expect(assignedHref).toBe(PROVIDER_PAGE));
    expect(authorizeUrl()).toContain(PROMPT_SELECT_ACCOUNT);
  });

  it('goes as soon as the person switches back to the tab', async () => {
    pickAccountWhenBack();
    renderGate(signedOut({ sessionExpired: true }));
    await screen.findByText(/Sign in with Microsoft/);

    fireEvent(document, new Event('visibilitychange'));

    await waitFor(() => expect(assignedHref).toBe(PROVIDER_PAGE));
  });

  it('goes to Microsoft\'s account picker after someone signs out', async () => {
    pickAccountNextTime();
    renderGate(signedOut());

    await waitFor(() => expect(assignedHref).toBe(PROVIDER_PAGE));
    expect(authorizeUrl()).toContain(PROMPT_SELECT_ACCOUNT);
  });

  it('shows the button after a trip came back still signed out', async () => {
    pauseAutoSignIn();
    renderGate(signedOut());

    expect(await screen.findByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('goes straight to Microsoft to approve an MCP client', async () => {
    setSearch('?mcp_auth=pending-123');
    renderGate(signedOut());

    await waitFor(() => expect(assignedHref).toBe(PROVIDER_PAGE));
    expect((global.fetch as Mock).mock.calls[0][0]).toContain(
      'return_to=' + encodeURIComponent('/?mcp_auth=pending-123'),
    );
  });

  it('shows the button to approve an MCP client when paused', async () => {
    setSearch('?mcp_auth=pending-123');
    pauseAutoSignIn();
    renderGate(signedOut());

    expect(await screen.findByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('says the sign-in could not be finished, and shows the button, when the server gave up', async () => {
    setSearch('?q=meals&sign_in=failed');
    const replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {});
    renderGate(signedOut());

    expect(await screen.findByText(SIGN_IN_FAILED_MESSAGE)).toBeInTheDocument();
    expect(screen.getByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
    expect(replaceState.mock.calls.map((call) => call[2])).toEqual(['/?q=meals']);
    expect(autoSignInPaused()).toBe(true);
    replaceState.mockRestore();
  });

  it('says the account is not allowed, and the button asks for the account picker', async () => {
    setSearch('?q=meals&sign_in=not_allowed');
    const replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {});
    renderGate(signedOut());

    expect(await screen.findByText(SIGN_IN_NOT_ALLOWED_MESSAGE)).toBeInTheDocument();
    expect(screen.queryByText(SIGN_IN_FAILED_MESSAGE)).not.toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
    expect(replaceState.mock.calls.map((call) => call[2])).toEqual(['/?q=meals']);
    replaceState.mockRestore();

    fireEvent.click(screen.getByText(/Sign in with Microsoft/));

    await waitFor(() => expect(assignedHref).toBe(PROVIDER_PAGE));
    expect(authorizeUrl()).toContain(PROMPT_SELECT_ACCOUNT);
  });

  it('after an ordinary failure, the button signs in without the account picker', async () => {
    setSearch('?sign_in=failed');
    const replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {});
    renderGate(signedOut());

    fireEvent.click(await screen.findByText(/Sign in with Microsoft/));

    await waitFor(() => expect(assignedHref).toBe(PROVIDER_PAGE));
    expect(authorizeUrl()).not.toContain('prompt=');
    replaceState.mockRestore();
  });

  it('says so too while approving an MCP client', async () => {
    setSearch('?mcp_auth=pending-123&sign_in=failed');
    const replaceState = vi.spyOn(window.history, 'replaceState').mockImplementation(() => {});
    renderGate(signedOut());

    expect(await screen.findByText(SIGN_IN_FAILED_MESSAGE)).toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
    expect(replaceState.mock.calls.map((call) => call[2])).toEqual(['/?mcp_auth=pending-123']);
    replaceState.mockRestore();
  });

  it('shows the app to someone signed in', () => {
    renderGate(signedOut({
      isAuthenticated: true,
      user: {
        id: '1', email: 'a@b.com', first_name: null, last_name: null, display_name: null,
        is_active: true, is_verified: true, is_superuser: false,
        created_at: null, updated_at: null,
      } as unknown as AuthContextValue['user'],
    }));

    expect(screen.getByText('the app')).toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
  });
});
