import '@testing-library/jest-dom/vitest';
import { vi } from 'vitest';
import { randomUUID } from 'crypto';
import { TextDecoder, TextEncoder } from 'util';

// Every test gets the axios stand-in in __mocks__/axios.ts, so no test
// reaches a real server. Vitest uses that file wherever a test calls
// vi.mock('axios') without a factory. A test that needs other behaviour gives
// vi.mock('axios') its own factory.
vi.mock('axios');

// Charts render as an empty stand-in (src/testMocks/reactPlotly.tsx):
// plotly.js draws with browser features jsdom doesn't have. Tests that check
// what is plotted mock the module themselves.
vi.mock('./components/charts/Plot', () => import('./testMocks/reactPlotly'));

// Polyfill ResizeObserver for jsdom test environment
global.ResizeObserver = class ResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
};

// Polyfill crypto.randomUUID for jsdom test environment
if (!global.crypto) {
  (global as any).crypto = {};
}
if (!(global.crypto as any).randomUUID) {
  (global.crypto as any).randomUUID = randomUUID;
}

// jsdom does not expose TextEncoder/TextDecoder, but the `docx` package
// used by the Word-export utility needs them to pack a Document into a Blob.
// Polyfill from Node's built-in `util` module.
if (typeof (globalThis as any).TextEncoder === 'undefined') {
  (globalThis as any).TextEncoder = TextEncoder;
}
if (typeof (globalThis as any).TextDecoder === 'undefined') {
  (globalThis as any).TextDecoder = TextDecoder;
}

// jsdom 16 ships a Blob without .arrayBuffer() — polyfill via FileReader so
// JSZip (and any other binary consumer) can read docx Blobs in tests.
if (typeof Blob !== 'undefined' && typeof Blob.prototype.arrayBuffer !== 'function') {
  (Blob.prototype as any).arrayBuffer = function arrayBuffer(this: Blob): Promise<ArrayBuffer> {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.onerror = () => reject(reader.error);
      reader.readAsArrayBuffer(this);
    });
  };
}
