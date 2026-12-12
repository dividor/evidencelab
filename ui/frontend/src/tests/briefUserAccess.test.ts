import { briefUserAccess } from '../components/brief/briefUserAccess';

describe('briefUserAccess', () => {
  test('a signed-in user gets their own bucket', () => {
    expect(briefUserAccess(true, { id: 'u1', is_superuser: false })).toEqual({
      userKey: 'u1',
      loggedIn: true,
      isAdmin: false,
    });
  });

  test('a signed-in superuser is an administrator', () => {
    expect(briefUserAccess(true, { id: 'u2', is_superuser: true }).isAdmin).toBe(true);
  });

  test('no one is signed in without a user', () => {
    expect(briefUserAccess(true, null)).toEqual({ userKey: null, loggedIn: false, isAdmin: false });
    expect(briefUserAccess(true, undefined)).toEqual({ userKey: null, loggedIn: false, isAdmin: false });
  });

  test('with the user module off even a superuser is anonymous', () => {
    expect(briefUserAccess(false, { id: 'u2', is_superuser: true })).toEqual({
      userKey: null,
      loggedIn: false,
      isAdmin: false,
    });
  });
});
