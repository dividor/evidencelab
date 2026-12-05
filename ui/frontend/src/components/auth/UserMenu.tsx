import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useAuth } from '../../hooks/useAuth';
import { useCloseOnOutsideClick } from '../../hooks/useCloseOnOutsideClick';
import type { AuthUser } from '../../types/auth';
import EnvironmentalImpactModal from './EnvironmentalImpactModal';
import LoginModal from './LoginModal';
import ProfileModal from './ProfileModal';
import SavedResearchModal from '../SavedResearchModal';

interface UserMenuProps {
  personalImpactEnabled?: boolean;
  onAdminClick?: () => void;
  onLoadResearch?: (id: string) => void;
}

function userInitials(user: AuthUser | null): string {
  if (user?.first_name || user?.last_name) {
    return [user.first_name?.[0], user.last_name?.[0]]
      .filter(Boolean)
      .join('')
      .toUpperCase()
      .slice(0, 2);
  }
  return user?.email?.charAt(0).toUpperCase() || '?';
}

/** The signed-out button, which opens the sign-in dialog. */
export function SignedOutMenu({
  showLogin,
  onOpenLogin,
  onCloseLogin,
  resetPasswordToken,
}: {
  showLogin: boolean;
  onOpenLogin: () => void;
  onCloseLogin: () => void;
  resetPasswordToken: string | null;
}) {
  return (
    <>
      <button
        className="user-menu-trigger user-menu-trigger-anonymous"
        onClick={onOpenLogin}
        title="Sign in"
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
          <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
          <circle cx="12" cy="7" r="4" />
        </svg>
      </button>
      {showLogin && (
        <LoginModal
          onClose={onCloseLogin}
          resetToken={resetPasswordToken}
          autoSignIn
        />
      )}
    </>
  );
}

/** The signed-in person's menu: their name, then the choices open to them. */
export function UserMenuDropdown({
  user,
  showImpact,
  showSavedResearch,
  showAdmin,
  onProfile,
  onImpact,
  onSavedResearch,
  onAdmin,
  onSignOut,
}: {
  user: AuthUser | null;
  showImpact: boolean;
  showSavedResearch: boolean;
  showAdmin: boolean;
  onProfile: () => void;
  onImpact: () => void;
  onSavedResearch: () => void;
  onAdmin: () => void;
  onSignOut: () => void;
}) {
  return (
    <div className="dropdown-menu user-menu-dropdown">
      <div className="user-menu-header">
        <strong>{user?.display_name || user?.email}</strong>
        {user?.display_name && (
          <span className="user-menu-email">{user?.email}</span>
        )}
      </div>
      <button className="dropdown-item" onClick={onProfile}>
        Profile
      </button>
      {showImpact && (
        <button className="dropdown-item" onClick={onImpact}>
          Environmental impact
        </button>
      )}
      {showSavedResearch && (
        <button className="dropdown-item" onClick={onSavedResearch}>
          Saved Research
        </button>
      )}
      {showAdmin && (
        <button className="dropdown-item" onClick={onAdmin}>
          Admin
        </button>
      )}
      <button className="dropdown-item user-menu-logout" onClick={onSignOut}>
        Sign Out
      </button>
    </div>
  );
}

const UserMenu: React.FC<UserMenuProps> = ({ onAdminClick, onLoadResearch, personalImpactEnabled }) => {
  const {
    user, isAuthenticated, isLoading, logout,
    verificationMessage, resetPasswordToken, clearResetPasswordToken,
  } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const [showLogin, setShowLogin] = useState(false);
  const [showProfile, setShowProfile] = useState(false);
  const [impactUserId, setImpactUserId] = useState<string>();
  const [showSavedResearch, setShowSavedResearch] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const closeMenu = useCallback(() => setMenuOpen(false), []);
  const triggerRef = useRef<HTMLButtonElement>(null);
  useCloseOnOutsideClick(containerRef, menuOpen, closeMenu);

  // Auto-open the login modal when a verification message arrives
  useEffect(() => {
    if (verificationMessage && !isAuthenticated) {
      setShowLogin(true);
    }
  }, [verificationMessage, isAuthenticated]);

  // Auto-open the login modal in reset-password mode
  useEffect(() => {
    if (resetPasswordToken) {
      setShowLogin(true);
    }
  }, [resetPasswordToken]);

  if (isLoading) return null;

  if (!isAuthenticated) {
    return (
      <SignedOutMenu
        showLogin={showLogin}
        onOpenLogin={() => setShowLogin(true)}
        onCloseLogin={() => { setShowLogin(false); clearResetPasswordToken(); }}
        resetPasswordToken={resetPasswordToken}
      />
    );
  }

  return (
    <>
      <div className="dropdown-container" ref={containerRef}>
        <button
          className="user-menu-trigger"
          ref={triggerRef}
          onClick={() => setMenuOpen(!menuOpen)}
          title={user?.email || 'User menu'}
        >
          {userInitials(user)}
        </button>
        {menuOpen && (
          <UserMenuDropdown
            user={user}
            showImpact={Boolean(personalImpactEnabled && user)}
            showSavedResearch={Boolean(onLoadResearch)}
            showAdmin={Boolean(user?.is_superuser && onAdminClick)}
            onProfile={() => { setShowProfile(true); setMenuOpen(false); }}
            onImpact={() => { if (user) setImpactUserId(user.id); closeMenu(); }}
            onSavedResearch={() => { setShowSavedResearch(true); setMenuOpen(false); }}
            onAdmin={() => { onAdminClick?.(); setMenuOpen(false); }}
            onSignOut={() => { logout(); setMenuOpen(false); }}
          />
        )}
      </div>
      {showProfile && (
        <ProfileModal onClose={() => setShowProfile(false)} />
      )}
      {personalImpactEnabled && user && impactUserId === user.id && (
        <EnvironmentalImpactModal onClose={() => {
          setImpactUserId(undefined);
          requestAnimationFrame(() => triggerRef.current?.focus());
        }} />
      )}
      {showSavedResearch && onLoadResearch && (
        <SavedResearchModal
          onClose={() => setShowSavedResearch(false)}
          onLoadResearch={(id: string) => {
            setShowSavedResearch(false);
            onLoadResearch(id);
          }}
        />
      )}
    </>
  );
};

export default UserMenu;
