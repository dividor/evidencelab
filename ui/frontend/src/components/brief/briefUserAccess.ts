import type { AuthUser } from '../../types/auth';

/**
 * What the Brief tab offers the person using it. Signed-in users (when the
 * user module is on) get their own saved-briefs bucket, keyed by their id, and
 * Brief Central; anonymous users share one bucket kept in the browser.
 * Administrators (superusers) also get the All Briefs tab.
 */
export const briefUserAccess = (
  userModule: boolean,
  user: Pick<AuthUser, 'id' | 'is_superuser'> | null | undefined,
): { userKey: string | null; loggedIn: boolean; isAdmin: boolean } => {
  const userKey = userModule && user ? String(user.id) : null;
  const loggedIn = userKey != null;
  return { userKey, loggedIn, isAdmin: loggedIn && !!user?.is_superuser };
};
