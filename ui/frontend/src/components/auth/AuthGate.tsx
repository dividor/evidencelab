import React, { useEffect, useRef, useState } from 'react';
import { USER_MODULE, USER_MODULE_MODE } from '../../config';
import { useAuth } from '../../hooks/useAuth';
import {
  acknowledgeSignInFailure,
  autoSignInPaused,
  signInFailureHere,
} from '../../utils/oauthSignIn';
import LoginModal from './LoginModal';

/**
 * When USER_MODULE_MODE is "on_active", blocks all content behind a
 * non-dismissable login modal until the user authenticates.
 *
 * If the session expired (401 or inactivity timeout), the modal shows an
 * informational banner so the user understands why they need to sign in again.
 *
 * When the deployment offers only one way to sign in (Microsoft or Google), the
 * modal goes straight to that provider's sign-in page. After someone signs out
 * or their session times out, it asks the provider for its account picker, so
 * they are not signed straight back in (see pickAccountNextTime). After a trip
 * to the provider came back still signed out in this tab, it shows the button
 * instead (see pauseAutoSignIn).
 *
 * The server starts a sign-in it could not finish again by itself, once. When
 * that fails too, it sends the browser back with a mark in the address
 * (signInFailureHere): the gate takes the mark out, and the modal says the
 * sign-in could not be finished and shows the button. An account whose email
 * domain the site doesn't allow comes back with a mark of its own, and the
 * modal says that instead. Where sign-in is
 * optional, the modal opens over the app and can be closed.
 *
 * Where sign-in is required, nothing is shown until the session check has
 * answered, so the app never flashes up before the sign-in page.
 *
 * MCP OAuth flow: when the URL contains ?mcp_auth=<pending_id>, the gate
 * always shows the login modal regardless of USER_MODULE_MODE.  Once the
 * user authenticates, it redirects the browser to /mcp/complete?pending=...
 * to finalise the OAuth handshake with the MCP client.
 */
export const AuthGate: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, isLoading, sessionExpired } = useAuth();
  const redirectedRef = useRef(false);
  const [signInFailed] = useState(signInFailureHere);
  const [failureClosed, setFailureClosed] = useState(false);

  useEffect(() => {
    if (signInFailed) acknowledgeSignInFailure();
  }, [signInFailed]);

  const autoSignIn = !signInFailed && !autoSignInPaused();

  // Detect MCP OAuth flow from URL params
  const params = new URLSearchParams(window.location.search);
  const mcpAuth = params.get('mcp_auth');

  // After login completes during an MCP auth flow, redirect to /mcp/complete
  useEffect(() => {
    if (mcpAuth && user && !redirectedRef.current) {
      redirectedRef.current = true;
      window.location.href = `/mcp/complete?pending=${encodeURIComponent(mcpAuth)}`;
    }
  }, [mcpAuth, user]);

  if ((mcpAuth || USER_MODULE_MODE === 'on_active') && isLoading) {
    return null;
  }

  // MCP auth flow: always show login modal until authenticated
  if (mcpAuth && !user) {
    return (
      <LoginModal
        onClose={() => {}}
        required
        sessionExpired={false}
        autoSignIn={autoSignIn}
        signInFailed={signInFailed}
      />
    );
  }

  // MCP auth flow: show loading state while redirecting
  if (mcpAuth && user) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh', fontFamily: 'sans-serif', color: '#5B8FA8' }}>
        Completing authorization...
      </div>
    );
  }

  if (USER_MODULE_MODE === 'on_active' && !user) {
    return (
      <LoginModal
        onClose={() => {}}
        required
        sessionExpired={sessionExpired}
        autoSignIn={autoSignIn}
        signInFailed={signInFailed}
      />
    );
  }

  const showFailure = USER_MODULE && signInFailed !== null && !failureClosed && !isLoading && !user;
  return (
    <>
      {children}
      {showFailure && (
        <LoginModal onClose={() => setFailureClosed(true)} autoSignIn={false} signInFailed={signInFailed} />
      )}
    </>
  );
};
