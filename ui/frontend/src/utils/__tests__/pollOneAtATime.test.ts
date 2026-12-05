import { pollOneAtATime } from '../pollOneAtATime';

const setVisibility = (state: 'visible' | 'hidden') =>
  Object.defineProperty(document, 'visibilityState', { value: state, configurable: true });

/** Let pending promise callbacks run. */
const settle = async () => {
  for (let i = 0; i < 5; i += 1) await Promise.resolve();
};

describe('pollOneAtATime', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    setVisibility('visible');
  });

  afterEach(() => {
    vi.useRealTimers();
    setVisibility('visible');
  });

  it('asks every interval while answers come back', async () => {
    const ask = vi.fn().mockResolvedValue(undefined);
    const stop = pollOneAtATime(ask, 2000);

    expect(ask).not.toHaveBeenCalled();
    for (let turn = 1; turn <= 3; turn += 1) {
      vi.advanceTimersByTime(2000);
      await settle();
      expect(ask).toHaveBeenCalledTimes(turn);
    }
    stop();
  });

  it('does not ask again until the last answer has arrived, however long it takes', async () => {
    let answer: () => void = () => {};
    const ask = vi.fn(() => new Promise<void>((resolve) => { answer = resolve; }));
    const stop = pollOneAtATime(ask, 2000);

    vi.advanceTimersByTime(2000);
    await settle();
    expect(ask).toHaveBeenCalledTimes(1);

    // The server takes a minute: a fixed timer would have asked 30 more times.
    vi.advanceTimersByTime(60_000);
    await settle();
    expect(ask).toHaveBeenCalledTimes(1);

    answer();
    await settle();
    vi.advanceTimersByTime(2000);
    await settle();
    expect(ask).toHaveBeenCalledTimes(2);
    stop();
  });

  it('asks nothing while the tab is hidden, and carries on when it shows again', async () => {
    const ask = vi.fn().mockResolvedValue(undefined);
    const stop = pollOneAtATime(ask, 2000);

    setVisibility('hidden');
    vi.advanceTimersByTime(20_000);
    await settle();
    expect(ask).not.toHaveBeenCalled();

    setVisibility('visible');
    vi.advanceTimersByTime(2000);
    await settle();
    expect(ask).toHaveBeenCalledTimes(1);
    stop();
  });

  it('keeps asking in a hidden tab when told to (a session must stay alive)', async () => {
    const ask = vi.fn().mockResolvedValue(undefined);
    const stop = pollOneAtATime(ask, 2000, { whileHidden: true });

    setVisibility('hidden');
    vi.advanceTimersByTime(2000);
    await settle();

    expect(ask).toHaveBeenCalledTimes(1);
    stop();
  });

  it('stops when told to, even while a request is out', async () => {
    let answer: () => void = () => {};
    const ask = vi.fn(() => new Promise<void>((resolve) => { answer = resolve; }));
    const stop = pollOneAtATime(ask, 2000);
    vi.advanceTimersByTime(2000);
    await settle();

    stop();
    answer();
    await settle();
    vi.advanceTimersByTime(10_000);
    await settle();

    expect(ask).toHaveBeenCalledTimes(1);
  });
});
