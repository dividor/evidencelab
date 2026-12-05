import fs from 'fs';
import os from 'os';
import path from 'path';
import {
  checkBuild,
  findEval,
  findInlineFonts,
  findInlineScripts,
  findNodeGlobal,
  findSourceMaps,
  RUNS_TEXT_AS_CODE,
  USES_NODE_GLOBAL,
} from '../../scripts/check-build';

const PAGE = '<!doctype html><html><head><script type="module" crossorigin src="/assets/index-abc.js"></script></head><body><div id="root"></div></body></html>';

const STYLESHEET = 'assets/index.css';

/** A build folder holding the given files (relative path -> contents). */
const fakeBuild = (files) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'check-build-'));
  for (const [file, contents] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(dir, file)), { recursive: true });
    fs.writeFileSync(path.join(dir, file), contents);
  }
  return dir;
};

describe('check-build: inline scripts', () => {
  test('a page that only loads scripts from files has none', () => {
    expect(findInlineScripts(PAGE)).toEqual([]);
  });

  test('finds scripts with no src, whatever their attributes', () => {
    const html = '<script>window.x = 1</script><SCRIPT type="module">go()</SCRIPT><script src="/a.js"></script>';

    expect(findInlineScripts(html)).toEqual(['<script>', '<SCRIPT type="module">']);
  });

  test('a data-src attribute is not a src', () => {
    expect(findInlineScripts('<script data-src="/a.js">go()</script>')).toEqual([]);
  });
});

describe('check-build: source maps', () => {
  test('finds .map files and sourceMappingURL comments in scripts and stylesheets', () => {
    const dir = fakeBuild({
      'index.html': PAGE,
      'assets/index.js': 'go()',
      'assets/index.js.map': '{}',
      'assets/vendor.mjs': 'go()\n//# sourceMappingURL=vendor.mjs.map',
      [STYLESHEET]: 'a{}\n/*# sourceMappingURL=index.css.map */',
      'docs/page.md': 'sourceMappingURL= in a doc is only text',
    });

    expect(findSourceMaps(dir).sort()).toEqual(
      [STYLESHEET, 'assets/index.js.map', 'assets/vendor.mjs'].map((file) => path.normalize(file)),
    );
  });
});

describe('check-build: fonts', () => {
  test('finds stylesheets with fonts written in as data: addresses', () => {
    const dir = fakeBuild({
      'index.html': PAGE,
      [STYLESHEET]: "@font-face{src:url(data:font/woff2;base64,AAAA)}",
      'assets/old.css': "@font-face{src:url(data:application/x-font-woff;base64,AAAA)}",
      'assets/fonts.css': "@font-face{src:url(/assets/open-sans.woff2)}",
      'assets/index.js': 'img.src="data:image/svg+xml,<svg/>"',
      // A library's own code may mention one; only what the page loads counts.
      'pdfjs/1.0.0/pdf.min.js': 'src="url(data:font/opentype;base64,"',
    });

    expect(findInlineFonts(dir).sort()).toEqual([STYLESHEET, 'assets/old.css'].map((file) => path.normalize(file)));
  });
});

describe('check-build: eval', () => {
  test.each([
    'eval(code)',
    'globalThis.eval(r)',
    'x=(0,eval)(s)',
    'Function(`return this`)()',
    'new Function("a", "return a")',
    'a=new Function',
  ])('%s runs text as code', (script) => {
    expect(RUNS_TEXT_AS_CODE.test(script)).toBe(true);
  });

  test.each([
    'isFunction(a)',
    'retrieval(a)',
    'x.Function(a)',
    'case`eval`:throw TypeError(`unable to deserialize `+e)',
    'typeof a=="function"',
  ])('%s does not', (script) => {
    expect(RUNS_TEXT_AS_CODE.test(script)).toBe(false);
  });

  test('only scripts are checked', () => {
    const dir = fakeBuild({
      'index.html': PAGE,
      'assets/index.js': 'go()',
      'assets/worker.mjs': 'self.eval(code)',
      'docs/security.md': 'Never call eval(input).',
    });

    expect(findEval(dir)).toEqual([path.normalize('assets/worker.mjs')]);
  });
});

describe('check-build: Node global', () => {
  test.each([
    // What plotly.js's chart code became when Vite left `global` in place.
    'v2=s(((e,t)=>{var n=_2();t.exports=typeof global.matchMedia==`function`?!global.matchMedia(`(hover: none)`).matches:n}))',
    'x=global["Symbol"]',
    'global (fn)',
  ])('%s uses it', (script) => {
    expect(USES_NODE_GLOBAL.test(script)).toBe(true);
  });

  test.each([
    'typeof globalThis.matchMedia',
    'options.global.x',
    'myglobal.x',
    'e.addStyleRule(`global-x`)',
    'cls="global.css"',
    'typeof global>"u"',
  ])('%s does not', (script) => {
    expect(USES_NODE_GLOBAL.test(script)).toBe(false);
  });

  test('only scripts are checked', () => {
    const dir = fakeBuild({
      'index.html': PAGE,
      'assets/index.js': 'go()',
      'assets/chart.js': 'var hover=global.matchMedia("(hover: none)")',
      'docs/build.md': 'Vite replaces global.x with globalThis.x.',
    });

    expect(findNodeGlobal(dir)).toEqual([path.normalize('assets/chart.js')]);
  });
});

describe('check-build: the whole build', () => {
  test('a clean build has nothing to report', () => {
    const dir = fakeBuild({ 'index.html': PAGE, 'assets/index-abc.js': 'go()', [STYLESHEET]: 'a{}' });

    expect(checkBuild(dir)).toEqual([]);
  });

  test('reports every problem, one sentence each', () => {
    const dir = fakeBuild({
      'index.html': '<script>boot()</script>',
      'assets/index.js': 'eval(x)',
      'assets/chart.js': 'global.matchMedia(q)',
      'assets/index.js.map': '{}',
      [STYLESHEET]: '@font-face{src:url(data:font/woff2;base64,AAAA)}',
    });

    expect(checkBuild(dir)).toEqual([
      'index.html has an inline script, which the Content-Security-Policy blocks: <script>',
      `The build publishes a source map: ${path.normalize('assets/index.js.map')}`,
      `A font is written in as a data: address, which the Content-Security-Policy blocks: ${path.normalize(STYLESHEET)}`,
      `A script runs text as code (eval or Function), which the Content-Security-Policy blocks: ${path.normalize('assets/index.js')}`,
      `A script uses Node's global object, which browsers don't have: ${path.normalize('assets/chart.js')}`,
    ]);
  });

  test('a folder without index.html has not been built', () => {
    const dir = fakeBuild({ 'assets/index.js': 'go()' });

    expect(checkBuild(dir)).toEqual([`No index.html in ${dir}: run this after vite build`]);
  });
});
