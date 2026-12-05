import fs from 'fs';
import path from 'path';
import { PassThrough } from 'stream';
import pdfjsPackage from 'pdfjs-dist/package.json';
import {
  API_TIMEOUT_MS,
  apiProxy,
  devServerPlugin,
  isViteModuleRequest,
  normalizeBasePath,
  pdfjsContentType,
  pdfjsMiddleware,
} from '../../scripts/dev-server';

const FRONTEND_DIR = path.resolve(__dirname, '..', '..');
const PDFJS = `/pdfjs/${pdfjsPackage.version}`;

/** A response that records its headers and collects what is piped into it. */
const fakeResponse = () => {
  const res = new PassThrough();
  res.headers = {};
  res.setHeader = (name, value) => {
    res.headers[name] = value;
  };
  res.body = new Promise((resolve) => {
    const chunks = [];
    res.on('data', (chunk) => chunks.push(chunk));
    res.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
  });
  return res;
};

/** Runs a middleware; resolves with whether it passed the request on. */
const handle = (middleware, req, res = fakeResponse()) => {
  let passedOn = false;
  middleware(req, res, () => {
    passedOn = true;
  });
  return { passedOn, res };
};

describe('dev server: base path', () => {
  test.each([
    [undefined, ''],
    ['', ''],
    ['  ', ''],
    ['/', ''],
    ['evidence', '/evidence'],
    ['/evidence/', '/evidence'],
    [' /evidence// ', '/evidence'],
  ])('normalizeBasePath(%j) is %j', (raw, expected) => {
    expect(normalizeBasePath(raw)).toBe(expected);
  });
});

const HTTP_API_8000 = 'http://api:8000';

describe('dev server: API proxy', () => {
  test('sends /api/* to the API without the /api prefix', () => {
    const proxy = apiProxy(HTTP_API_8000);

    expect(Object.keys(proxy)).toEqual(['/api']);
    expect(proxy['/api'].target).toBe(HTTP_API_8000);
    expect(proxy['/api'].changeOrigin).toBe(true);
    expect(proxy['/api'].rewrite('/api/search?q=x')).toBe('/search?q=x');
    expect(proxy['/api'].rewrite('/api')).toBe('');
  });

  test('only drops a leading /api', () => {
    expect(apiProxy(HTTP_API_8000)['/api'].rewrite('/api/docs/api/x')).toBe('/docs/api/x');
  });

  test('waits two minutes for slow answers', () => {
    const proxy = apiProxy(HTTP_API_8000)['/api'];

    expect(API_TIMEOUT_MS).toBe(120000);
    expect(proxy.timeout).toBe(API_TIMEOUT_MS);
    expect(proxy.proxyTimeout).toBe(API_TIMEOUT_MS);
  });

  test.each([undefined, ''])('refuses to start without REACT_APP_API_URL (%j)', (target) => {
    expect(() => apiProxy(target)).toThrow('REACT_APP_API_URL is required for /api proxying.');
  });
});

describe('dev server: request log', () => {
  test.each(['/src/App.tsx', '/node_modules/.vite/deps/react.js', '/@vite/client', '/@react-refresh', '/@id/x', '/@fs/repo/x'])(
    '%s is one of Vite\'s own module requests',
    (url) => {
      expect(isViteModuleRequest(url)).toBe(true);
    },
  );

  test.each(['/', '/search?q=src', '/api/src/x', '/docs/index.md', '/favicon.ico'])(
    '%s is a page, file or API request',
    (url) => {
      expect(isViteModuleRequest(url)).toBe(false);
    },
  );

  test('the plugin logs page and API requests, leaves out module requests and passes all on', () => {
    const log = vi.fn();
    const middlewares = [];
    const plugin = devServerPlugin({ frontendDir: FRONTEND_DIR, basePath: '', log });

    plugin.configureServer({ middlewares: { use: (middleware) => middlewares.push(middleware) } });
    const [logger] = middlewares;

    expect(handle(logger, { method: 'GET', url: '/api/search?q=x' }).passedOn).toBe(true);
    expect(handle(logger, { method: 'GET', url: '/src/App.tsx' }).passedOn).toBe(true);
    expect(log.mock.calls).toEqual([['[UI] GET /api/search?q=x']]);
  });

  test('the plugin only runs with the development server', () => {
    const plugin = devServerPlugin({ frontendDir: FRONTEND_DIR, basePath: '' });

    expect(plugin.apply).toBe('serve');
    expect(plugin.name).toBe('evidencelab-dev-server');
  });
});

describe('dev server: PDF.js files', () => {
  test('modules are served as JavaScript, other files as text', () => {
    expect(pdfjsContentType(`${PDFJS}/pdf.min.js`)).toBe('text/javascript; charset=utf-8');
    expect(pdfjsContentType(`${PDFJS}/LICENSE`)).toBe('text/plain; charset=utf-8');
  });

  test('serves the installed pdf.min.mjs at the address the build copies it to', async () => {
    const { passedOn, res } = handle(pdfjsMiddleware(FRONTEND_DIR, ''), {
      method: 'GET',
      url: `${PDFJS}/pdf.min.js?v=1`,
    });

    expect(passedOn).toBe(false);
    expect(res.headers['Content-Type']).toBe('text/javascript; charset=utf-8');
    const installed = fs.readFileSync(
      path.join(FRONTEND_DIR, 'node_modules/pdfjs-dist/build/pdf.min.mjs'),
      'utf8',
    );
    expect(await res.body).toBe(installed);
  });

  test('serves the files under the base path when there is one', () => {
    const middleware = pdfjsMiddleware(FRONTEND_DIR, '/evidence');

    expect(handle(middleware, { method: 'GET', url: `/evidence${PDFJS}/LICENSE` }).passedOn).toBe(false);
    expect(handle(middleware, { method: 'GET', url: `${PDFJS}/LICENSE` }).passedOn).toBe(true);
  });

  test('passes on anything else: other paths, other versions, other methods', () => {
    const middleware = pdfjsMiddleware(FRONTEND_DIR, '');

    expect(handle(middleware, { method: 'GET', url: '/pdfjs/0.0.1/pdf.min.js' }).passedOn).toBe(true);
    expect(handle(middleware, { method: 'GET', url: '/search' }).passedOn).toBe(true);
    expect(handle(middleware, { method: 'POST', url: `${PDFJS}/pdf.min.js` }).passedOn).toBe(true);
  });
});
