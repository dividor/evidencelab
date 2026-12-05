import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

// The unit tests (`npm test`). Kept apart from vite.config.ts, whose
// development server needs REACT_APP_API_URL.
export default defineConfig({
  plugins: [react()],
  envPrefix: 'REACT_APP_',
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['src/setupTests.ts'],
    include: ['src/**/__tests__/**/*.{js,jsx,ts,tsx}', 'src/**/*.{spec,test}.{js,jsx,ts,tsx}'],
    // Every mock is reset before each test: its calls are forgotten and
    // implementations set with mockImplementation, mockReturnValue and the
    // like are dropped. Tests relied on this under Create React App (Jest's
    // resetMocks). One difference: vi.fn(impl) goes back to impl, and a
    // vi.spyOn spy to the real method, where Jest left both returning
    // undefined. No test depends on it: with the mocks made at module level
    // cleared the Jest way, every test still passed.
    mockReset: true,
  },
});
