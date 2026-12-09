import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// Dev: the browser calls /api/... and Vite forwards it to the FastAPI server (same origin, so the
// httpOnly session cookie just works). The /api prefix is stripped before it reaches FastAPI.
// Production: use the equivalent nginx location documented in web/README.md.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: false,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
  test: {
    environment: 'jsdom',
    testTimeout: 20000, // jsdom renders are slow on a loaded machine; 5 s timed out intermittently
    globals: true,
    exclude: ['e2e/**', 'node_modules/**', 'e2e-results/**'],
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    restoreMocks: true,
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/main.tsx', 'src/vite-env.d.ts', 'src/test/**', 'src/**/*.test.{ts,tsx}', 'src/api/types.ts'],
      reporter: ['text-summary', 'text', 'html'],
      thresholds: { statements: 90, branches: 90, functions: 90, lines: 90 },
    },
  },
});
