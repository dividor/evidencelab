import type { Mocked } from 'vitest';
import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import axios from 'axios';
import { AuthGate } from './AuthGate';
import { SIGN_IN_FAILED_MESSAGE } from './LoginModal';
import { AuthContext } from '../../hooks/useAuth';
import type { AuthContextValue } from '../../types/auth';

// Vitest moves these above the imports.
vi.mock('axios');
vi.mock('../../config', () => ({
  __esModule: true,
  default: '/api',
  API_KEY: '',
  USER_MODULE: true,
  USER_MODULE_MODE: 'on_passive',
}));

const mockedAxios = axios as Mocked<typeof axios>;

const signedOut: AuthContextValue = {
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
};

const renderGate = () =>
  render(
    <AuthContext.Provider value={signedOut}>
      <AuthGate>
        <div>the app</div>
      </AuthGate>
    </AuthContext.Provider>,
  );

describe('AuthGate where signing in is optional', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    mockedAxios.get.mockResolvedValue({
      data: {
        email_login_disabled: true,
        google_oauth_enabled: false,
        microsoft_oauth_enabled: true,
      },
    });
    global.fetch = vi.fn() as unknown as typeof fetch;
  });

  afterEach(() => window.history.replaceState(null, '', '/'));

  it('shows the app with no sign-in box on an ordinary page', () => {
    window.history.replaceState(null, '', '/?q=meals');
    renderGate();

    expect(screen.getByText('the app')).toBeInTheDocument();
    expect(screen.queryByText(SIGN_IN_FAILED_MESSAGE)).not.toBeInTheDocument();
  });

  it('opens the sign-in box over the app when the server gave up on a sign-in, and lets it close', async () => {
    window.history.replaceState(null, '', '/?q=meals&sign_in=failed');
    renderGate();

    expect(screen.getByText('the app')).toBeInTheDocument();
    expect(await screen.findByText(SIGN_IN_FAILED_MESSAGE)).toBeInTheDocument();
    expect(window.location.search).toBe('?q=meals');
    expect(global.fetch).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText('×'));

    expect(screen.queryByText(SIGN_IN_FAILED_MESSAGE)).not.toBeInTheDocument();
    expect(screen.getByText('the app')).toBeInTheDocument();
  });
});
