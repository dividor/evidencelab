import { useEffect, useRef, useState } from 'react';
import {
  accountPickRequested,
  AuthStatus,
  OAuthProvider,
  onlyOAuthProvider,
  pauseAutoSignIn,
  startOAuthSignIn,
  waitsForPersonToReturn,
  whenPersonReturns,
} from '../utils/oauthSignIn';

/**
 * When ENABLED and STATUS offers only one way to sign in, send the browser
 * straight to that provider's sign-in page instead of showing its button.
 * Returns the provider while that is under way, otherwise null.
 *
 * After a sign-out or a timeout in this tab (pickAccountNextTime), the trip
 * asks the provider for its account picker, so it does not sign the person
 * straight back in. After a timeout, or a sign-out in another tab
 * (pickAccountWhenBack), it also waits until the person comes back to the tab,
 * and shows the sign-in screen meanwhile: the sign-in it starts is only valid
 * for a few minutes. It waits only when MAY_WAIT: a sign-in screen someone
 * opened themselves has them there already.
 *
 * It goes once per sign-in screen. If the trip cannot start, ON_ERROR gets the
 * message and the button shows. Coming back with the browser's Back button
 * can restore the page exactly as it was left; the button shows then too.
 */
export function useAutoSignIn(
  status: AuthStatus | null,
  enabled: boolean,
  onError: (message: string) => void,
  mayWait: boolean,
): OAuthProvider | null {
  const [stopped, setStopped] = useState(false);
  const [personHere, setPersonHere] = useState(() => !(mayWait && waitsForPersonToReturn()));
  const startedRef = useRef(false);
  const provider = status ? onlyOAuthProvider(status) : null;
  const going = enabled && !stopped && provider !== null && personHere;

  useEffect(() => {
    if (personHere || !enabled) return undefined;
    return whenPersonReturns(() => setPersonHere(true));
  }, [personHere, enabled]);

  useEffect(() => {
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) setStopped(true);
    };
    window.addEventListener('pageshow', onPageShow);
    return () => window.removeEventListener('pageshow', onPageShow);
  }, []);

  useEffect(() => {
    if (!going || provider === null || startedRef.current) return;
    startedRef.current = true;
    const pickAccount = accountPickRequested();
    pauseAutoSignIn();
    startOAuthSignIn(provider, { pickAccount }).catch((err: Error) => {
      setStopped(true);
      onError(err.message);
    });
  }, [going, provider, onError]);

  return going ? provider : null;
}
