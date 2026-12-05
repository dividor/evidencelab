import fs from 'fs';
import path from 'path';

// The page the browser shows before the app's JavaScript has loaded.
const html = fs.readFileSync(path.join(__dirname, '../../index.html'), 'utf8');

describe('index.html loading state', () => {
  test('shows the orbiting-dots spinner inside #root until React replaces it', () => {
    const root = html.slice(html.indexOf('<div id="root">'), html.indexOf('<!-- Static links'));
    expect(root).toContain('class="boot-spinner"');
    expect(root.match(/<span><\/span>/g)).toHaveLength(5);
  });

  test('has no inline script, so the CSP (script-src without unsafe-inline) is unchanged', () => {
    // The one script is the app's entry, which the build replaces with the
    // address of the built file.
    expect(html.match(/<script\b[^>]*>/gi)).toEqual(['<script type="module" src="/src/index.tsx">']);
    expect(html).not.toMatch(/\son[a-z]+\s*=/i);
  });

  test('keeps the static links crawlers read', () => {
    expect(html).toContain('<a href="/privacy">');
    expect(html).toContain('<a href="/terms">');
  });
});
