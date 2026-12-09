/*
 * Playwright setup for the end-to-end journeys in web/e2e. They run against the real API and the real web app (nothing mocked),
 * read-only on the two November reference runs, so they never change plan data.
 *
 * Needs: the API on :8000 and the web app on :5173 (started here if not already running), and E2E_PASSWORD in the environment
 * (the local demo password from docs/RUN_LOCAL.md; it is not stored in any test file). Uses the installed Chrome.
 *   $env:E2E_PASSWORD='...'; npx playwright test            # all journeys
 *   npx playwright test --grep @smoke                        # the quick set for every pull request
 */
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './e2e',
  testMatch: '**/*.e2e.ts',
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: [['list'], ['junit', { outputFile: 'e2e-results/junit.xml' }], ['html', { outputFolder: 'e2e-results/html', open: 'never' }]],
  outputDir: 'e2e-results/artifacts',
  use: {
    baseURL: 'http://localhost:5173',
    channel: process.env.CI ? undefined : 'chrome',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'desktop', use: { ...devices['Desktop Chrome'], channel: process.env.CI ? undefined : 'chrome' } }],
  webServer: [
    {
      command: 'powershell -NoProfile -Command "cd ..; $env:APP_ENV=\'local\'; $env:MOZ_SEED_DEV_USERS=\'1\'; $env:MOZ_DEMO_LOGIN=\'1\'; $env:MOZ_INLINE_WORKER=\'1\'; .\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --app-dir api --port 8000"',
      url: 'http://localhost:8000/health',
      reuseExistingServer: true,
      timeout: 120_000,
    },
    { command: 'npm run dev', url: 'http://localhost:5173', reuseExistingServer: true, timeout: 60_000 },
  ],
});
