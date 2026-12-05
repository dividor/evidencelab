import { formatDurationSeconds } from '../components/admin/ActivityManager';

describe('ActivityManager: formatDurationSeconds', () => {
  test.each([
    [1250, '1.25s'],
    [0, '0.00s'],
    [999, '1.00s'],
    [null, '-'],
    [undefined, '-'],
  ])('%j ms is %j', (ms, expected) => {
    expect(formatDurationSeconds(ms)).toBe(expected);
  });
});
