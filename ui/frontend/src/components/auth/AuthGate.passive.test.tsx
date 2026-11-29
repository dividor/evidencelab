import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import axios from 'axios';
import { AuthGate } from './AuthGate';
import { SIGN_IN_FAILED_MESSAGE } from './LoginModal';
import { AuthContext } from '../../hooks/useAuth';
import type { AuthContextValue } from '../../types/auth';

// babel-jest hoists these above the imports.
jest.mock('axios');
jest.mock('../../config', () => ({
  __esModule: true,
  default: '/api',
  API_KEY: '',
  USER_MODULE: true,
  USER_MODULE_MODE: 'on_passive',
}));

const mockedAxios = axios as jest.Mocked<typeof axios>;

const signedOut: AuthContextValue = {
  user: null,
  token: null,
  isLoading: false,
  isAuthenticated: false,
  login: jest.fn(),
  register: jest.fn(),
  logout: jest.fn(),
  refreshUser: jest.fn(),
  sessionExpired: false,
  verificationMessage: null,
  clearVerificationMessage: jest.fn(),
  resetPasswordToken: null,
  clearResetPasswordToken: jest.fn(),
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
    global.fetch = jest.fn() as unknown as typeof fetch;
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
