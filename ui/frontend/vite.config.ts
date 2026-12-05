import path from 'node:path';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import { apiProxy, devServerPlugin, normalizeBasePath } from './scripts/dev-server.js';

// Settings come from REACT_APP_* variables, as they did under Create React
// App, so deployments keep their variable names. They are read from the
// environment and from .env files in this folder, and written into the page
// when it is built: changing one needs a new build.
const ENV_PREFIX = 'REACT_APP_';

// Font files. The Content-Security-Policy loads fonts from the site only
// (font-src 'self'), so they must stay files, never data: addresses.
const FONT_FILE = /\.(woff2?|ttf|otf|eot)$/i;

export default defineConfig(({ command, mode }) => {
  const frontendDir = import.meta.dirname;
  const env = loadEnv(mode, frontendDir, ENV_PREFIX);
  const serving = command === 'serve';

  return {
    plugins: [
      react(),
      devServerPlugin({ frontendDir, basePath: normalizeBasePath(env.REACT_APP_BASE_PATH) }),
    ],
    envPrefix: ENV_PREFIX,
    // Some libraries written for Node refer to its `global` object, which
    // browsers don't have: plotly.js's chart code checks
    // `global.matchMedia`, and the page stopped on load without this.
    // plotly.js builds its own bundles with the same replacement, and webpack
    // (which Create React App used) made it by default.
    define: { global: 'globalThis' },
    build: {
      // Dockerfile.prod, nginx and scripts/copy-pdfjs.js read the built site
      // from build/.
      outDir: path.join(frontendDir, 'build'),
      // No source maps: they would publish the app's readable source,
      // comments included, to anyone who opens the site.
      sourcemap: false,
      // Vite writes small files into the page as data: addresses. Fonts are
      // left as files (see FONT_FILE); other files follow Vite's default.
      assetsInlineLimit: (file: string) => (FONT_FILE.test(file) ? false : undefined),
    },
    server: {
      // Reachable from outside the ui container, and by the integration tests
      // at http://ui:3000 (the compose service's name).
      host: '0.0.0.0',
      port: Number(process.env.PORT ?? 3000),
      strictPort: true,
      allowedHosts: ['ui'],
      proxy: serving ? apiProxy(env.REACT_APP_API_URL) : undefined,
      // docker-compose.yml sets this: file change events don't always cross
      // into the container from the host's folder.
      watch: { usePolling: process.env.CHOKIDAR_USEPOLLING === 'true' },
    },
  };
});
