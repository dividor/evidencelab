export interface PollOptions {
  /**
   * Keep asking while the browser tab is hidden. Only for a request that must
   * go on when nobody is looking, such as keeping a session alive.
   */
  whileHidden?: boolean;
}

/**
 * Call ASK every INTERVAL_MS, but only once the previous call has finished,
 * and not while the browser tab is hidden. Returns the way to stop.
 *
 * A fixed timer (setInterval) asks again whether or not the last request has
 * been answered. When the server takes longer than the interval, requests pile
 * up on it faster than it can answer them; that once took a deployment down.
 * Here a slow server is simply asked less often. The app never uses
 * setInterval: noFixedTimers.test.ts fails the build if it does.
 *
 * ASK reports its own errors: one that it lets through ends the polling.
 */
export function pollOneAtATime(
  ask: () => Promise<unknown>,
  intervalMs: number,
  { whileHidden = false }: PollOptions = {},
): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const turn = async () => {
    if (whileHidden || document.visibilityState !== 'hidden') await ask();
    if (!stopped) timer = setTimeout(turn, intervalMs);
  };
  timer = setTimeout(turn, intervalMs);
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}
