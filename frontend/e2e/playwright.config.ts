/**
 * Browser smoke tests for the critical journeys (Phase 7). They run against a running
 * stack with the demo data (`seed_demo`), not against mocks:
 *
 *   scripts/dev.sh            # or the production-like compose stack
 *   E2E_BASE_URL=http://localhost:5173 npx playwright test -c e2e
 *
 * Each user signs in once per run and keeps one browser context (see users.ts).
 */
import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: '.',
  timeout: 45_000,
  retries: 0,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:5173',
    trace: 'off',
    viewport: { width: 1366, height: 900 },
  },
  testMatch: /\.e2e\.ts/,
})
