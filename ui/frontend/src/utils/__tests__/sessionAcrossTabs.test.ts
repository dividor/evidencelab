import {
  announceSignIn,
  announceSignOut,
  lastActivityInAnyTab,
  listenToOtherTabs,
  recordActivity,
} from '../sessionAcrossTabs';

/** What another tab's write looks like to this tab: a "storage" event. */
const fromAnotherTab = (key: string) =>
  window.dispatchEvent(
    new StorageEvent('storage', { key, newValue: window.localStorage.getItem(key) }),
  );

describe('recordActivity / lastActivityInAnyTab', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('uses this tab\'s own time when no tab has recorded activity', () => {
    expect(lastActivityInAnyTab(5000)).toBe(5000);
  });

  it('uses another tab\'s later activity', () => {
    recordActivity(90_000);
    expect(lastActivityInAnyTab(5000)).toBe(90_000);
  });

  it('ignores a stored time later than now, so a clock change cannot put off the timeout', () => {
    window.localStorage.setItem('evidencelab_last_activity', String(Date.now() + 86_400_000));
    expect(lastActivityInAnyTab(5000)).toBe(5000);
  });

  it('replaces a stored time later than now with the next activity', () => {
    window.localStorage.setItem('evidencelab_last_activity', String(Date.now() + 86_400_000));
    const now = Date.now();
    recordActivity(now);
    expect(lastActivityInAnyTab(0)).toBe(now);
  });

  it('keeps this tab\'s time when it is the later one', () => {
    recordActivity(5000);
    expect(lastActivityInAnyTab(90_000)).toBe(90_000);
  });

  it('writes at most once a second, since scrolling fires often', () => {
    recordActivity(10_000);
    recordActivity(10_500);
    expect(lastActivityInAnyTab(0)).toBe(10_000);
    recordActivity(11_000);
    expect(lastActivityInAnyTab(0)).toBe(11_000);
  });

  it('stores only a time', () => {
    recordActivity(12_345);
    expect(window.localStorage.getItem('evidencelab_last_activity')).toBe('12345');
  });
});

describe('announceSignOut / announceSignIn / listenToOtherTabs', () => {
  let stop: () => void = () => {};
  const onSignedOut = vi.fn();
  const onSignedIn = vi.fn();

  beforeEach(() => {
    window.localStorage.clear();
    onSignedOut.mockClear();
    onSignedIn.mockClear();
    stop = listenToOtherTabs({ onSignedOut, onSignedIn });
  });

  afterEach(() => stop());

  it('hears another tab time out', () => {
    announceSignOut('timeout');
    fromAnotherTab('evidencelab_signed_out');

    expect(onSignedOut).toHaveBeenCalledWith('timeout');
    expect(onSignedIn).not.toHaveBeenCalled();
  });

  it('hears another tab sign out', () => {
    announceSignOut('sign-out');
    fromAnotherTab('evidencelab_signed_out');

    expect(onSignedOut).toHaveBeenCalledWith('sign-out');
  });

  it('hears another tab sign in', () => {
    announceSignIn();
    fromAnotherTab('evidencelab_signed_in');

    expect(onSignedIn).toHaveBeenCalledTimes(1);
    expect(onSignedOut).not.toHaveBeenCalled();
  });

  it('ignores other keys and removed values', () => {
    window.dispatchEvent(new StorageEvent('storage', { key: 'something_else', newValue: '1' }));
    window.dispatchEvent(new StorageEvent('storage', { key: 'evidencelab_signed_in', newValue: null }));

    expect(onSignedIn).not.toHaveBeenCalled();
    expect(onSignedOut).not.toHaveBeenCalled();
  });

  it('stops listening when told to', () => {
    stop();
    announceSignIn();
    fromAnotherTab('evidencelab_signed_in');

    expect(onSignedIn).not.toHaveBeenCalled();
  });

  it('makes a repeated announcement a change, so other tabs hear it again', () => {
    const removeItem = vi.spyOn(Storage.prototype, 'removeItem');
    const setItem = vi.spyOn(Storage.prototype, 'setItem');

    announceSignIn();

    expect(removeItem).toHaveBeenCalledWith('evidencelab_signed_in');
    expect(setItem).toHaveBeenCalledWith('evidencelab_signed_in', expect.any(String));
    expect(removeItem.mock.invocationCallOrder[0]).toBeLessThan(
      setItem.mock.invocationCallOrder[0],
    );
    removeItem.mockRestore();
    setItem.mockRestore();
  });
});
