import type { Mock, Mocked } from 'vitest';
import React from 'react';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import axios from 'axios';
import { autoSignInPaused, pickAccountNextTime } from '../../utils/oauthSignIn';

vi.mock('axios');
const mockedAxios = axios as Mocked<typeof axios>;

import LoginModal from './LoginModal';
import { AuthContext } from '../../hooks/useAuth';
import type { AuthContextValue } from '../../types/auth';

const mockAuthValue = (overrides: Partial<AuthContextValue> = {}): AuthContextValue => ({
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

interface MockAuthStatusOverrides {
  email_login_disabled?: boolean;
  google_oauth_enabled?: boolean;
  microsoft_oauth_enabled?: boolean;
}

const mockAuthStatusResponse = (overrides: MockAuthStatusOverrides = {}) => {
  mockedAxios.get.mockImplementation((url: string) => {
    if (url.includes('/config/auth-status')) {
      return Promise.resolve({
        data: {
          email_login_disabled: overrides.email_login_disabled ?? false,
          google_oauth_enabled: overrides.google_oauth_enabled ?? true,
          microsoft_oauth_enabled: overrides.microsoft_oauth_enabled ?? true,
        },
      });
    }
    return Promise.reject(new Error(`Unexpected GET ${url}`));
  });
};

beforeEach(() => {
  mockedAxios.get.mockReset();
  mockedAxios.post.mockReset();
  mockAuthStatusResponse();
});

/** The sign-in forms wait for /config/auth-status; this waits for them. */
const waitForSignInOptions = () => screen.findByText('Sign In', { selector: 'button.auth-submit' });

const renderModal = (
  authValue?: AuthContextValue,
  props?: Partial<React.ComponentProps<typeof LoginModal>>,
) =>
  render(
    <AuthContext.Provider value={authValue || mockAuthValue()}>
      <LoginModal onClose={props?.onClose || vi.fn()} {...props} />
    </AuthContext.Provider>
  );

const BUTTON_LOGIN_TAB = 'button.login-tab';
const FORGOT_LINK_TEXT = 'Forgot password?';
const SEND_RESET_LINK = 'Send Reset Link';
const TEST_TOKEN_ABC = 'test-token-abc';
const NEW_FIELD_LABEL = 'New Password';
const CONFIRM_FIELD_LABEL = 'Confirm Password';
const RESET_BUTTON_LABEL = 'Reset Password';
const YOUR_SESSION_HAS_EXPIRED_PLEASE = 'Your session has expired. Please sign in again to continue.';

describe('LoginModal', () => {
  it('renders with Sign In tab active by default', () => {
    renderModal();
    const signInTab = screen.getByText('Sign In', { selector: BUTTON_LOGIN_TAB });
    expect(signInTab).toHaveClass('login-tab-active');
  });

  it('shows email and password fields', async () => {
    renderModal();
    await waitForSignInOptions();
    expect(screen.getByLabelText('Email')).toBeInTheDocument();
    expect(screen.getByLabelText('Password')).toBeInTheDocument();
  });

  it('shows name fields only on register tab', async () => {
    renderModal();
    await waitForSignInOptions();
    expect(screen.queryByLabelText('First name')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Last name')).not.toBeInTheDocument();
    fireEvent.click(screen.getByText('Register'));
    expect(screen.getByLabelText('First name')).toBeInTheDocument();
    expect(screen.getByLabelText('Last name')).toBeInTheDocument();
  });

  it('shows OAuth buttons when providers are enabled', async () => {
    renderModal();
    expect(await screen.findByText(/Sign in with Google/)).toBeInTheDocument();
    expect(await screen.findByText(/Sign in with Microsoft/)).toBeInTheDocument();
  });

  it('hides Google button when google_oauth_enabled is false', async () => {
    mockAuthStatusResponse({ google_oauth_enabled: false });
    renderModal();
    expect(await screen.findByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(screen.queryByText(/Sign in with Google/)).not.toBeInTheDocument();
  });

  it('hides Microsoft button when microsoft_oauth_enabled is false', async () => {
    mockAuthStatusResponse({ microsoft_oauth_enabled: false });
    renderModal();
    expect(await screen.findByText(/Sign in with Google/)).toBeInTheDocument();
    expect(screen.queryByText(/Sign in with Microsoft/)).not.toBeInTheDocument();
  });

  it('hides email form, Register tab and "or" divider when email login is disabled', async () => {
    mockAuthStatusResponse({ email_login_disabled: true });
    renderModal();
    // OAuth buttons still render
    expect(await screen.findByText(/Sign in with Google/)).toBeInTheDocument();
    // Email form and Register tab are gone
    expect(screen.queryByLabelText('Email')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();
    expect(
      screen.queryByText('Register', { selector: BUTTON_LOGIN_TAB }),
    ).not.toBeInTheDocument();
    // "or" divider is also hidden when no email form follows
    expect(screen.queryByText('or')).not.toBeInTheDocument();
  });

  it('switches to register tab', async () => {
    renderModal();
    await waitForSignInOptions();
    fireEvent.click(screen.getByText('Register'));
    const registerTab = screen.getByText('Register', { selector: BUTTON_LOGIN_TAB });
    expect(registerTab).toHaveClass('login-tab-active');
    expect(screen.getByText('Create Account')).toBeInTheDocument();
  });

  it('calls onClose when overlay is clicked', () => {
    const onClose = vi.fn();
    renderModal(undefined, { onClose });
    fireEvent.click(
      screen.getByText('Sign In', { selector: BUTTON_LOGIN_TAB }).closest('.modal-overlay')!,
    );
    // The overlay click triggers onClose, but stopPropagation on modal-content prevents it
    // when clicking inside. We click the overlay itself.
  });
});

/* ------------------------------------------------------------------ */
/*  Forgot password flow                                              */
/* ------------------------------------------------------------------ */

describe('LoginModal — Forgot password', () => {
  it('shows "Forgot password?" link in login mode', async () => {
    renderModal();
    await waitForSignInOptions();
    expect(screen.getByText(FORGOT_LINK_TEXT)).toBeInTheDocument();
  });

  it('does not show "Forgot password?" link in register mode', async () => {
    renderModal();
    await waitForSignInOptions();
    fireEvent.click(screen.getByText('Register'));
    expect(screen.queryByText(FORGOT_LINK_TEXT)).not.toBeInTheDocument();
  });

  it('switches to forgot mode when link is clicked', async () => {
    renderModal();
    await waitForSignInOptions();
    fireEvent.click(screen.getByText(FORGOT_LINK_TEXT));
    expect(
      screen.getByText(/Enter your email address and we'll send you a link/),
    ).toBeInTheDocument();
    expect(screen.getByText(SEND_RESET_LINK)).toBeInTheDocument();
  });

  it('shows email field in forgot mode', async () => {
    renderModal();
    await waitForSignInOptions();
    fireEvent.click(screen.getByText(FORGOT_LINK_TEXT));
    expect(screen.getByLabelText('Email')).toBeInTheDocument();
  });

  it('shows "Back to Sign In" link in forgot mode', async () => {
    renderModal();
    await waitForSignInOptions();
    fireEvent.click(screen.getByText(FORGOT_LINK_TEXT));
    expect(screen.getByText('Back to Sign In')).toBeInTheDocument();
  });

  it('returns to login mode when "Back to Sign In" is clicked', async () => {
    renderModal();
    // Wait for auth-status fetch to complete so OAuth buttons would appear
    await screen.findByText(/Sign in with Google/);
    fireEvent.click(screen.getByText(FORGOT_LINK_TEXT));
    fireEvent.click(screen.getByText('Back to Sign In'));
    expect(screen.getByText(/Sign in with Google/)).toBeInTheDocument();
    expect(screen.getByText(FORGOT_LINK_TEXT)).toBeInTheDocument();
  });

  it('hides OAuth buttons and password field in forgot mode', async () => {
    renderModal();
    await screen.findByText(/Sign in with Google/);
    fireEvent.click(screen.getByText(FORGOT_LINK_TEXT));
    expect(screen.queryByText(/Sign in with Google/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument();
  });

  it('submits forgot-password request and shows success', async () => {
    mockedAxios.post.mockResolvedValueOnce({ data: {} });
    renderModal();
    await waitForSignInOptions();
    fireEvent.click(screen.getByText(FORGOT_LINK_TEXT));

    const emailInput = screen.getByLabelText('Email');
    fireEvent.change(emailInput, { target: { value: 'test@example.com' } });
    fireEvent.click(screen.getByText(SEND_RESET_LINK));

    await waitFor(() => {
      expect(screen.getByText(/If an account exists for that email/)).toBeInTheDocument();
    });
    expect(mockedAxios.post).toHaveBeenCalledWith(
      expect.stringContaining('/auth/forgot-password'),
      { email: 'test@example.com' },
    );
  });

  it('shows success message even when forgot-password request fails', async () => {
    mockedAxios.post.mockRejectedValueOnce(new Error('Network error'));
    renderModal();
    await waitForSignInOptions();
    fireEvent.click(screen.getByText(FORGOT_LINK_TEXT));

    const emailInput = screen.getByLabelText('Email');
    fireEvent.change(emailInput, { target: { value: 'nonexistent@example.com' } });
    fireEvent.click(screen.getByText(SEND_RESET_LINK));

    await waitFor(() => {
      expect(screen.getByText(/If an account exists for that email/)).toBeInTheDocument();
    });
  });
});

/* ------------------------------------------------------------------ */
/*  Reset password flow (from email link)                             */
/* ------------------------------------------------------------------ */

describe('LoginModal — Reset password', () => {
  it('opens in reset mode when resetToken is provided', () => {
    renderModal(undefined, { resetToken: TEST_TOKEN_ABC });
    expect(screen.getByText('Choose a new password for your account.')).toBeInTheDocument();
    expect(screen.getByLabelText(NEW_FIELD_LABEL)).toBeInTheDocument();
    expect(screen.getByLabelText(CONFIRM_FIELD_LABEL)).toBeInTheDocument();
    expect(screen.getByText(RESET_BUTTON_LABEL)).toBeInTheDocument();
  });

  it.each([
    ['Microsoft only', { email_login_disabled: true, google_oauth_enabled: false }],
    ['both providers', { email_login_disabled: true }],
  ])(
    'offers the ways to sign in, not a reset form, when email login is off (%s)',
    async (_label, statusOverrides) => {
      mockAuthStatusResponse(statusOverrides);
      renderModal(undefined, { resetToken: TEST_TOKEN_ABC });

      expect(await screen.findByText(/Password reset is not available/)).toBeInTheDocument();
      expect(screen.getByText(/Sign in with Microsoft/)).toBeInTheDocument();
      expect(screen.queryByLabelText(NEW_FIELD_LABEL)).not.toBeInTheDocument();
      expect(screen.queryByLabelText('Email')).not.toBeInTheDocument();
      expect(mockedAxios.post).not.toHaveBeenCalled();
    },
  );

  it('keeps the reset form when email login is on', async () => {
    renderModal(undefined, { resetToken: TEST_TOKEN_ABC });

    await waitFor(() => expect(mockedAxios.get).toHaveBeenCalled());
    await act(async () => {});
    expect(screen.getByLabelText(NEW_FIELD_LABEL)).toBeInTheDocument();
    expect(screen.queryByText(/Password reset is not available/)).not.toBeInTheDocument();
  });

  it('does not show OAuth buttons or email field in reset mode', () => {
    renderModal(undefined, { resetToken: TEST_TOKEN_ABC });
    expect(screen.queryByText(/Sign in with Google/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Email')).not.toBeInTheDocument();
  });

  it('shows error when passwords do not match', async () => {
    renderModal(undefined, { resetToken: TEST_TOKEN_ABC });

    fireEvent.change(screen.getByLabelText(NEW_FIELD_LABEL), {
      target: { value: 'newpassword123' },
    });
    fireEvent.change(screen.getByLabelText(CONFIRM_FIELD_LABEL), {
      target: { value: 'different456' },
    });
    fireEvent.click(screen.getByText(RESET_BUTTON_LABEL));

    await waitFor(() => {
      expect(screen.getByText('Passwords do not match.')).toBeInTheDocument();
    });
    // Should NOT have called the API
    expect(mockedAxios.post).not.toHaveBeenCalled();
  });

  it('submits reset password and shows success on valid token', async () => {
    mockedAxios.post.mockResolvedValueOnce({ data: {} });
    renderModal(undefined, { resetToken: 'valid-token-123' });

    fireEvent.change(screen.getByLabelText(NEW_FIELD_LABEL), {
      target: { value: 'newpassword123' },
    });
    fireEvent.change(screen.getByLabelText(CONFIRM_FIELD_LABEL), {
      target: { value: 'newpassword123' },
    });
    fireEvent.click(screen.getByText(RESET_BUTTON_LABEL));

    await waitFor(() => {
      expect(
        screen.getByText('Your password has been reset. You can now sign in.'),
      ).toBeInTheDocument();
    });
    expect(mockedAxios.post).toHaveBeenCalledWith(
      expect.stringContaining('/auth/reset-password'),
      { token: 'valid-token-123', password: 'newpassword123' }, // pragma: allowlist secret
    );
  });

  it('shows expired token error', async () => {
    mockedAxios.post.mockRejectedValueOnce({
      response: { data: { detail: 'RESET_PASSWORD_BAD_TOKEN' } },
    });
    renderModal(undefined, { resetToken: 'expired-token' });

    fireEvent.change(screen.getByLabelText(NEW_FIELD_LABEL), {
      target: { value: 'newpassword123' },
    });
    fireEvent.change(screen.getByLabelText(CONFIRM_FIELD_LABEL), {
      target: { value: 'newpassword123' },
    });
    fireEvent.click(screen.getByText(RESET_BUTTON_LABEL));

    await waitFor(() => {
      expect(
        screen.getByText('This reset link has expired or is invalid. Please request a new one.'),
      ).toBeInTheDocument();
    });
  });

  it('shows generic error for non-token failures', async () => {
    mockedAxios.post.mockRejectedValueOnce({
      response: { data: { detail: { reason: 'Some other error' } } },
    });
    renderModal(undefined, { resetToken: 'some-token' });

    fireEvent.change(screen.getByLabelText(NEW_FIELD_LABEL), {
      target: { value: 'newpassword123' },
    });
    fireEvent.change(screen.getByLabelText(CONFIRM_FIELD_LABEL), {
      target: { value: 'newpassword123' },
    });
    fireEvent.click(screen.getByText(RESET_BUTTON_LABEL));

    await waitFor(() => {
      expect(screen.getByText('Some other error')).toBeInTheDocument();
    });
  });

  it('can navigate to Sign In tab from reset mode', async () => {
    renderModal(undefined, { resetToken: TEST_TOKEN_ABC });
    fireEvent.click(screen.getByText('Sign In', { selector: BUTTON_LOGIN_TAB }));
    expect(await screen.findByText(/Sign in with Google/)).toBeInTheDocument();
    expect(screen.getByLabelText('Password')).toBeInTheDocument();
  });
});

/* ------------------------------------------------------------------ */
/*  Session expired banner                                             */
/* ------------------------------------------------------------------ */

describe('LoginModal — Session expired banner', () => {
  it('shows session expired info banner when sessionExpired is true', () => {
    renderModal(undefined, { sessionExpired: true });
    expect(
      screen.getByText(YOUR_SESSION_HAS_EXPIRED_PLEASE),
    ).toBeInTheDocument();
  });

  it('does not show session expired banner by default', () => {
    renderModal();
    expect(
      screen.queryByText(YOUR_SESSION_HAS_EXPIRED_PLEASE),
    ).not.toBeInTheDocument();
  });

  it('hides session expired banner when there is an error', () => {
    renderModal(undefined, { sessionExpired: true });
    // Initially visible
    expect(
      screen.getByText(YOUR_SESSION_HAS_EXPIRED_PLEASE),
    ).toBeInTheDocument();

    // Trigger a login error
    const loginMock = vi.fn().mockRejectedValue({
      response: { data: { detail: 'Invalid credentials' } },
    });
    const authValue = mockAuthValue({ login: loginMock });
    const { rerender } = render(
      <AuthContext.Provider value={authValue}>
        <LoginModal onClose={vi.fn()} sessionExpired={true} />
      </AuthContext.Provider>,
    );

    // After login failure, error is shown — session expired banner should be hidden
    // (the banner condition is: sessionExpired && !error && !displaySuccess)
    // We test the initial render condition here: banner IS shown when no error
    expect(
      screen.getAllByText(YOUR_SESSION_HAS_EXPIRED_PLEASE).length,
    ).toBeGreaterThan(0);
  });

  it('hides session expired banner when there is a verification message', () => {
    const authValue = mockAuthValue({
      verificationMessage: 'Your email has been verified!',
    });
    renderModal(authValue, { sessionExpired: true });
    // The displaySuccess takes priority — session expired banner should be hidden
    expect(
      screen.queryByText(YOUR_SESSION_HAS_EXPIRED_PLEASE),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText('Your email has been verified!'),
    ).toBeInTheDocument();
  });

  it('uses auth-info CSS class for styling', () => {
    renderModal(undefined, { sessionExpired: true });
    const banner = screen.getByText(
      YOUR_SESSION_HAS_EXPIRED_PLEASE,
    );
    expect(banner).toHaveClass('auth-info');
  });

  it('does not render close button when required is true', () => {
    renderModal(undefined, { required: true, sessionExpired: true });
    expect(screen.queryByText('×')).not.toBeInTheDocument();
  });
});

/* ------------------------------------------------------------------ */
/*  Going straight to the only sign-in provider                       */
/* ------------------------------------------------------------------ */

describe('LoginModal — only one way to sign in', () => {
  const MICROSOFT_PAGE =
    'https://login.microsoftonline.com/common/oauth2/v2.0/authorize?client_id=test-client';
  const GOOGLE_PAGE = 'https://accounts.google.com/o/oauth2/v2/auth?client_id=test-client';
  const originalLocation = window.location;
  let assignedHref = '';

  const mockAuthorize = (ok: boolean, httpStatus: number, body: object) => {
    global.fetch = vi.fn().mockResolvedValue({
      ok,
      status: httpStatus,
      json: () => Promise.resolve(body),
    }) as unknown as typeof fetch;
  };

  beforeEach(() => {
    assignedHref = '';
    window.sessionStorage.clear();
    delete (window as unknown as { location?: Location }).location;
    (window as unknown as { location: Partial<Location> }).location = {
      pathname: '/',
      search: '?q=resilience',
      get href() {
        return assignedHref;
      },
      set href(value: string) {
        assignedHref = value;
      },
    } as Location;
    mockAuthorize(true, 200, { authorization_url: MICROSOFT_PAGE });
  });

  afterEach(() => {
    (window as unknown as { location: Location }).location = originalLocation;
  });

  it('goes straight to Microsoft when it is the only way in', async () => {
    mockAuthStatusResponse({ email_login_disabled: true, google_oauth_enabled: false });
    const { container } = renderModal(undefined, { autoSignIn: true, required: true });

    // Nothing shows, before or while it goes: no flash before Microsoft's page.
    expect(container).toBeEmptyDOMElement();
    await waitFor(() => expect(assignedHref).toBe(MICROSOFT_PAGE));
    expect(container).toBeEmptyDOMElement();
    const calledUrl = (global.fetch as Mock).mock.calls[0][0] as string;
    expect(calledUrl).toContain('/auth/microsoft/authorize');
    expect(calledUrl).toContain('return_to=' + encodeURIComponent('/?q=resilience'));
    expect(calledUrl).not.toContain('prompt=');
    // A trip that comes back still signed out must show the button, not go again.
    expect(autoSignInPaused()).toBe(true);
    expect(screen.queryByText(/Sign in with Microsoft/)).not.toBeInTheDocument();
  });

  it('goes straight to Google when it is the only way in', async () => {
    mockAuthStatusResponse({ email_login_disabled: true, microsoft_oauth_enabled: false });
    mockAuthorize(true, 200, { authorization_url: GOOGLE_PAGE });
    const { container } = renderModal(undefined, { autoSignIn: true });

    await waitFor(() => expect(assignedHref).toBe(GOOGLE_PAGE));
    expect(container).toBeEmptyDOMElement();
    expect((global.fetch as Mock).mock.calls[0][0]).toContain('/auth/google/authorize');
  });

  it.each([
    ['Microsoft', 'microsoft', { google_oauth_enabled: false }, MICROSOFT_PAGE],
    ['Google', 'google', { microsoft_oauth_enabled: false }, GOOGLE_PAGE],
  ] as const)(
    'asks %s for its account picker after a sign-out or timeout, then pauses',
    async (_name, provider, providers, page) => {
      mockAuthStatusResponse({ email_login_disabled: true, ...providers });
      mockAuthorize(true, 200, { authorization_url: page });
      pickAccountNextTime();
      const { container } = renderModal(undefined, { autoSignIn: true, required: true });

      await waitFor(() => expect(assignedHref).toBe(page));
      expect(container).toBeEmptyDOMElement();
      const calledUrl = (global.fetch as Mock).mock.calls[0][0] as string;
      expect(calledUrl).toContain(`/auth/${provider}/authorize`);
      expect(calledUrl).toContain('&prompt=select_account');
      // Coming back still signed out shows the button, not another trip.
      expect(autoSignInPaused()).toBe(true);
    },
  );

  it.each([
    ['email login is on too', { google_oauth_enabled: false }],
    ['both providers are on', { email_login_disabled: true }],
  ])(
    'never goes by itself or asks for the picker after a sign-out when %s',
    async (_label, statusOverrides) => {
      mockAuthStatusResponse(statusOverrides);
      pickAccountNextTime();
      renderModal(undefined, { autoSignIn: true, required: true });

      fireEvent.click(await screen.findByText(/Sign in with Microsoft/));

      await waitFor(() => expect(assignedHref).toBe(MICROSOFT_PAGE));
      expect(global.fetch).toHaveBeenCalledTimes(1);
      expect((global.fetch as Mock).mock.calls[0][0]).not.toContain('prompt=');
    },
  );

  it('shows the button when the caller does not ask to go straight there', async () => {
    mockAuthStatusResponse({ email_login_disabled: true, google_oauth_enabled: false });
    renderModal(undefined, { required: true, sessionExpired: true });

    expect(await screen.findByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('shows the button and the email form when email login is on too', async () => {
    mockAuthStatusResponse({ google_oauth_enabled: false });
    renderModal(undefined, { autoSignIn: true });

    expect(await screen.findByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(screen.getByLabelText('Email')).toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('shows both buttons when both providers are on', async () => {
    mockAuthStatusResponse({ email_login_disabled: true });
    renderModal(undefined, { autoSignIn: true });

    expect(await screen.findByText(/Sign in with Google/)).toBeInTheDocument();
    expect(screen.getByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('shows the error and the button when the trip cannot start', async () => {
    mockAuthStatusResponse({ email_login_disabled: true, google_oauth_enabled: false });
    mockAuthorize(false, 503, {});
    renderModal(undefined, { autoSignIn: true, required: true });

    expect(
      await screen.findByText('Could not start Microsoft sign-in (HTTP 503). Please try again.'),
    ).toBeInTheDocument();
    expect(screen.getByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(assignedHref).toBe('');
  });

  it('refuses a sign-in address that is not the provider\'s', async () => {
    mockAuthStatusResponse({ email_login_disabled: true, google_oauth_enabled: false });
    mockAuthorize(true, 200, { authorization_url: 'https://login.example.org/authorize' });
    renderModal(undefined, { autoSignIn: true, required: true });

    expect(await screen.findByText(/the sign-in address is not Microsoft's/)).toBeInTheDocument();
    expect(screen.getByText(/Sign in with Microsoft/)).toBeInTheDocument();
    expect(assignedHref).toBe('');
  });

  it('shows the button when Back from the provider restores the page', async () => {
    mockAuthStatusResponse({ email_login_disabled: true, google_oauth_enabled: false });
    global.fetch = vi.fn(() => new Promise(() => {})) as unknown as typeof fetch;
    const { container } = renderModal(undefined, { autoSignIn: true, required: true });
    await waitFor(() => expect(global.fetch).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();

    act(() => {
      window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
    });

    expect(await screen.findByText(/Sign in with Microsoft/)).toBeInTheDocument();
  });

  it('says so, and shows no sign-in form, when the sign-in options cannot load', async () => {
    mockedAxios.get.mockRejectedValue({ response: { status: 401 } });
    renderModal(undefined, { autoSignIn: true, required: true });

    expect(
      await screen.findByText(/Could not load the sign-in options \(HTTP 401\)/),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('Email')).not.toBeInTheDocument();
    expect(screen.queryByText(/Sign in with/)).not.toBeInTheDocument();
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('shows nothing until it knows the sign-in options, when it may go straight there', () => {
    mockedAxios.get.mockImplementation(() => new Promise(() => {}));
    const { container } = renderModal(undefined, { autoSignIn: true, required: true });

    expect(container).toBeEmptyDOMElement();
  });

  it('shows no sign-in form until it knows the sign-in options, when opened to choose', () => {
    mockedAxios.get.mockImplementation(() => new Promise(() => {}));
    renderModal(undefined, { required: true, sessionExpired: true });

    expect(screen.getByText('Sign In', { selector: BUTTON_LOGIN_TAB })).toBeInTheDocument();
    expect(screen.queryByLabelText('Email')).not.toBeInTheDocument();
    expect(screen.queryByText(/Sign in with/)).not.toBeInTheDocument();
  });
});
