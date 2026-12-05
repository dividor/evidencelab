import fs from 'fs';
import os from 'os';
import path from 'path';

/*
 * The app never uses setInterval.
 *
 * A fixed timer repeats whether or not the last turn has finished. Used to
 * ask the API for something, it sends requests faster than a slow server can
 * answer them, and they pile up. One page doing that every two seconds once
 * took a deployment down: the API ran out of database connections and the
 * database ran out of memory.
 *
 * To repeat a request, use pollOneAtATime (utils/pollOneAtATime.ts): it asks
 * again only after the last answer has arrived. For anything else, chain
 * setTimeout calls, so each turn starts when the one before it has ended.
 */

const SRC = path.resolve(__dirname, '..');

const isTest = (file: string) =>
  /\.test\.tsx?$/.test(file) || file.includes(`${path.sep}__tests__${path.sep}`)
  || file.includes(`${path.sep}tests${path.sep}`) || path.basename(file) === 'setupTests.ts';

function sourceFiles(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return sourceFiles(full);
    return /\.tsx?$/.test(entry.name) && !isTest(full) ? [full] : [];
  });
}

/** Lines of FILE that call setInterval, as "path:line". */
function fixedTimers(file: string): string[] {
  return fs.readFileSync(file, 'utf8').split('\n')
    .map((line, index) => ({ line, at: `${path.relative(SRC, file)}:${index + 1}` }))
    .filter(({ line }) => /\bsetInterval\s*\(/.test(line))
    .map(({ at }) => at);
}

test('the app has source files to check', () => {
  expect(sourceFiles(SRC).length).toBeGreaterThan(100);
});

test('no app code uses setInterval: repeat a request with pollOneAtATime, anything else with chained setTimeout', () => {
  expect(sourceFiles(SRC).flatMap(fixedTimers)).toEqual([]);
});

test('the check finds a fixed timer when there is one', () => {
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'timers-')), 'Example.tsx');
  fs.writeFileSync(file, 'const a = 1;\nconst t = setInterval(load, 2000);\n');
  expect(fixedTimers(file)).toEqual([`${path.relative(SRC, file)}:2`]);
});
