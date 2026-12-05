/**
 * What the development server (`npm start`, vite.config.ts) adds to Vite:
 *
 * - /api/* goes to the API at REACT_APP_API_URL, with the /api prefix
 *   dropped, as nginx does in production. The proxy adds no API key: the page
 *   sends its own session cookie or key, as it does in production.
 * - PDF.js is served at the addresses the production build copies it to
 *   (scripts/copy-pdfjs.js), straight from node_modules.
 * - Each request for a page, a file from public/ or the API is logged as
 *   `[UI] GET /path`. Vite's own requests for source modules (/src/...,
 *   /node_modules/..., /@vite/...) are left out: a page load makes hundreds.
 */
import fs from 'node:fs';
import path from 'node:path';
import { installedPackageDir, pdfjsRoutes } from './copy-pdfjs.js';

// Slow API responses (AI summaries, Brief sections) can take up to two minutes.
export const API_TIMEOUT_MS = 120000;

/** The base path the app is served under, as src/config.ts reads it: '' or '/name'. */
export function normalizeBasePath(rawPath) {
  const trimmed = (rawPath || '').trim().replace(/\/+$/, '');
  if (!trimmed) return '';
  return trimmed.startsWith('/') ? trimmed : `/${trimmed}`;
}

/** Vite's server.proxy setting for the API. */
export function apiProxy(apiTarget) {
  if (!apiTarget) {
    throw new Error('REACT_APP_API_URL is required for /api proxying.');
  }
  return {
    '/api': {
      target: apiTarget,
      changeOrigin: true,
      rewrite: (requestPath) => requestPath.replace(/^\/api/, ''),
      proxyTimeout: API_TIMEOUT_MS,
      timeout: API_TIMEOUT_MS,
    },
  };
}

// /@react-refresh is a single file; the others are folders.
const VITE_MODULE_REQUEST = /^\/(?:(?:src|node_modules|@vite|@id|@fs)\/|@react-refresh(?:[/?]|$))/;

export function isViteModuleRequest(url) {
  return VITE_MODULE_REQUEST.test(url);
}

/** Content type for a PDF.js file, by the name it is served under. */
export function pdfjsContentType(route) {
  return path.extname(route) === '.js' ? 'text/javascript; charset=utf-8' : 'text/plain; charset=utf-8';
}

/** Middleware serving PDF.js files under `${basePath}/pdfjs/<version>/`. */
export function pdfjsMiddleware(frontendDir, basePath) {
  const files = new Map(
    pdfjsRoutes(installedPackageDir(frontendDir)).map(([route, file]) => [`${basePath}${route}`, file]),
  );
  return (req, res, next) => {
    const requestPath = req.url.split('?')[0];
    const file = req.method === 'GET' ? files.get(requestPath) : undefined;
    if (!file) {
      next();
      return;
    }
    res.setHeader('Content-Type', pdfjsContentType(requestPath));
    fs.createReadStream(file).pipe(res);
  };
}

function requestLogger(log) {
  return (req, res, next) => {
    if (!isViteModuleRequest(req.url)) {
      log(`[UI] ${req.method} ${req.url}`);
    }
    next();
  };
}

/** Vite plugin adding the request log and the PDF.js files to the dev server. */
export function devServerPlugin({ frontendDir, basePath, log = console.log }) {
  return {
    name: 'evidencelab-dev-server',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use(requestLogger(log));
      server.middlewares.use(pdfjsMiddleware(frontendDir, basePath));
    },
  };
}
