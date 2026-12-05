/**
 * Checks the production build before it ships (`postbuild`, after
 * copy-pdfjs). Fails the build if:
 *
 * - index.html has an inline <script>. The pages' Content-Security-Policy
 *   allows scripts from the site only (script-src 'self'), so a browser would
 *   refuse to run it (SECURITY.md, "Security Headers").
 * - any source map is published, as a .map file or a sourceMappingURL comment
 *   in a script or stylesheet. Source maps show anyone who opens the site the
 *   app's readable source, comments included.
 * - a stylesheet carries a font as a data: address, which is how Vite writes
 *   small files in. The policy loads fonts from the site only (font-src
 *   'self'), so the browser would refuse it.
 * - a script runs text as code with eval or the Function constructor. The
 *   Content-Security-Policy forbids both (no 'unsafe-eval'), so the browser
 *   would stop that code. The full plotly.js bundle brought one in, through
 *   its map charts (src/components/charts/Plot.tsx).
 * - a script uses Node's `global` object, which browsers don't have: the page
 *   stops with "global is not defined" as soon as it loads. plotly.js's chart
 *   code uses it; vite.config.ts replaces it with globalThis (`define`).
 *
 * vite.config.ts already builds without any of these. This check makes sure a
 * change to the build setup or a dependency can't bring one back without
 * anyone noticing.
 */
import fs from 'node:fs';
import path from 'node:path';

const SCRIPT_TAG = /<script\b([^>]*)>/gi;
const SOURCE_MAP_COMMENT = /[#@]\s*sourceMappingURL=/;
const CHECKED_FOR_COMMENTS = new Set(['.js', '.mjs', '.css']);
const SCRIPTS = new Set(['.js', '.mjs']);
const INLINE_FONT = /data:(?:font\/|application\/(?:x-)?font)/;
// eval(...), x.eval(...), (0, eval)(...), Function(...) and new Function(...).
// Names that only end in "eval" or "Function" (isFunction, retrieval) and
// methods called Function do not match.
export const RUNS_TEXT_AS_CODE = /(?<![\w$.])eval\s*\(|\.eval\s*\(|\(\s*0\s*,\s*eval\s*\)|(?<![\w$.])Function\s*\(|\bnew\s+Function\b/;
// global.x, global[x] and global(...). Not a property called global (a.global),
// a longer name (globalThis, myglobal) or the word inside a string ('global-').
export const USES_NODE_GLOBAL = /(?<![\w$.'"`-])global\s*[.[(]/;

/** The opening tags of <script> elements in the page that have no src. */
export function findInlineScripts(html) {
  return [...html.matchAll(SCRIPT_TAG)]
    .filter(([, attributes]) => !/\bsrc\s*=/i.test(attributes))
    .map(([tag]) => tag);
}

function listFiles(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? listFiles(full) : [full];
  });
}

/** Files under buildDir that are, or point to, a source map (relative paths). */
export function findSourceMaps(buildDir) {
  return listFiles(buildDir)
    .filter((file) => {
      const extension = path.extname(file);
      if (extension === '.map') return true;
      return CHECKED_FOR_COMMENTS.has(extension) && SOURCE_MAP_COMMENT.test(fs.readFileSync(file, 'utf8'));
    })
    .map((file) => path.relative(buildDir, file));
}

/** Scripts under buildDir whose code matches the pattern (relative paths). */
function findScripts(buildDir, pattern) {
  return listFiles(buildDir)
    .filter((file) => SCRIPTS.has(path.extname(file)) && pattern.test(fs.readFileSync(file, 'utf8')))
    .map((file) => path.relative(buildDir, file));
}

/** Scripts under buildDir that run text as code (relative paths). */
export function findEval(buildDir) {
  return findScripts(buildDir, RUNS_TEXT_AS_CODE);
}

/** Scripts under buildDir that use Node's `global` (relative paths). */
export function findNodeGlobal(buildDir) {
  return findScripts(buildDir, USES_NODE_GLOBAL);
}

/** Stylesheets under buildDir with a font as a data: address. */
export function findInlineFonts(buildDir) {
  return listFiles(buildDir)
    .filter((file) => path.extname(file) === '.css' && INLINE_FONT.test(fs.readFileSync(file, 'utf8')))
    .map((file) => path.relative(buildDir, file));
}

/** Every problem found in the build, as a sentence each; none when it can ship. */
export function checkBuild(buildDir) {
  const indexFile = path.join(buildDir, 'index.html');
  if (!fs.existsSync(indexFile)) {
    return [`No index.html in ${buildDir}: run this after vite build`];
  }
  const problems = findInlineScripts(fs.readFileSync(indexFile, 'utf8')).map(
    (tag) => `index.html has an inline script, which the Content-Security-Policy blocks: ${tag}`,
  );
  for (const file of findSourceMaps(buildDir)) {
    problems.push(`The build publishes a source map: ${file}`);
  }
  for (const file of findInlineFonts(buildDir)) {
    problems.push(`A font is written in as a data: address, which the Content-Security-Policy blocks: ${file}`);
  }
  for (const file of findEval(buildDir)) {
    problems.push(`A script runs text as code (eval or Function), which the Content-Security-Policy blocks: ${file}`);
  }
  for (const file of findNodeGlobal(buildDir)) {
    problems.push(`A script uses Node's global object, which browsers don't have: ${file}`);
  }
  return problems;
}

// Run as a script (`node scripts/check-build.js`), not imported.
if (path.resolve(process.argv[1]) === import.meta.filename) {
  const buildDir = path.join(path.resolve(import.meta.dirname, '..'), 'build');
  const problems = checkBuild(buildDir);
  if (problems.length > 0) {
    throw new Error(`[check-build] The build can't ship:\n- ${problems.join('\n- ')}`);
  }
  console.log(`[check-build] ${buildDir} has no inline script, source map, inline font, eval or Node global`);
}
