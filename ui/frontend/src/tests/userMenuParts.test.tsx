import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { SignedOutMenu, UserMenuDropdown } from '../components/auth/UserMenu';
import type { AuthUser } from '../types/auth';

vi.mock('../components/auth/LoginModal', () => ({
  default: ({ onClose, resetToken }: { onClose: () => void; resetToken: string | null }) => (
    <div role="dialog" aria-label="Sign in dialog">
      reset token: {String(resetToken)}
      <button onClick={onClose}>Close sign in</button>
    </div>
  ),
}));

const PROFILE = 'Profile';
const SIGN_OUT = 'Sign Out';
const ENVIRONMENTAL_IMPACT = 'Environmental impact';
const SAVED_RESEARCH = 'Saved Research';
const ALICE_EMAIL = 'alice@example.com';
// The code from a password-reset link.
const RESET_LINK_CODE = 'tok';

const USER: AuthUser = {
  id: 'u1',
  email: ALICE_EMAIL,
  first_name: 'Alice',
  last_name: 'Baker',
  display_name: 'Alice Baker',
  is_active: true,
  is_verified: true,
  is_superuser: false,
  created_at: null,
  updated_at: null,
};

describe('UserMenu: SignedOutMenu', () => {
  test('the button asks to open sign in; the dialog is shown only when asked', () => {
    const onOpenLogin = vi.fn();
    const { rerender } = render(
      <SignedOutMenu showLogin={false} onOpenLogin={onOpenLogin} onCloseLogin={vi.fn()} resetPasswordToken={null} />,
    );

    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(screen.getByTitle('Sign in'));
    expect(onOpenLogin).toHaveBeenCalledTimes(1);

    const onCloseLogin = vi.fn();
    rerender(
      <SignedOutMenu showLogin onOpenLogin={onOpenLogin} onCloseLogin={onCloseLogin} resetPasswordToken={RESET_LINK_CODE} />,
    );
    expect(screen.getByRole('dialog')).toHaveTextContent('reset token: tok');
    fireEvent.click(screen.getByText('Close sign in'));
    expect(onCloseLogin).toHaveBeenCalledTimes(1);
  });
});

describe('UserMenu: UserMenuDropdown', () => {
  const actions = () => ({
    onProfile: vi.fn(),
    onImpact: vi.fn(),
    onSavedResearch: vi.fn(),
    onAdmin: vi.fn(),
    onSignOut: vi.fn(),
  });

  test('shows the name and email, Profile and Sign Out, and only the choices allowed', () => {
    render(<UserMenuDropdown user={USER} showImpact={false} showSavedResearch={false} showAdmin={false} {...actions()} />);

    expect(screen.getByText('Alice Baker')).toBeInTheDocument();
    expect(screen.getByText(ALICE_EMAIL)).toBeInTheDocument();
    expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual([PROFILE, SIGN_OUT]);
  });

  test('without a display name, shows the email once', () => {
    render(<UserMenuDropdown user={{ ...USER, display_name: null }} showImpact={false} showSavedResearch={false}
      showAdmin={false} {...actions()} />);

    expect(screen.getAllByText(ALICE_EMAIL)).toHaveLength(1);
  });

  test('every choice calls its own action', () => {
    const handlers = actions();
    render(<UserMenuDropdown user={USER} showImpact showSavedResearch showAdmin {...handlers} />);

    expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual(
      [PROFILE, ENVIRONMENTAL_IMPACT, SAVED_RESEARCH, 'Admin', SIGN_OUT],
    );
    fireEvent.click(screen.getByText(PROFILE));
    fireEvent.click(screen.getByText(ENVIRONMENTAL_IMPACT));
    fireEvent.click(screen.getByText(SAVED_RESEARCH));
    fireEvent.click(screen.getByText('Admin'));
    fireEvent.click(screen.getByText(SIGN_OUT));
    for (const handler of Object.values(handlers)) expect(handler).toHaveBeenCalledTimes(1);
  });
});
