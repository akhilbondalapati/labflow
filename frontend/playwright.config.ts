import { defineConfig, devices } from '@playwright/test'

import { WEB } from './e2e/stack.ts'

const desktop = { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 900 } }

// `make e2e` starts a stack of its own for these tests, with an empty database.
export default defineConfig({
  testDir: 'e2e',
  outputDir: 'node_modules/.tmp/e2e',
  forbidOnly: Boolean(process.env.CI),
  // A test that only passes the second time has found something, so nothing is repeated.
  retries: 0,
  fullyParallel: true,
  workers: 4,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  use: { baseURL: WEB, trace: 'retain-on-failure' },
  projects: [
    // First the uploads into an empty database, then everything that needs data, and the outages when nobody else
    // is asking.
    { name: 'uploads', testMatch: 'uploads.spec.ts', use: desktop },
    {
      name: 'desktop',
      testIgnore: ['uploads.spec.ts', 'outages.spec.ts'],
      use: desktop,
      dependencies: ['uploads'],
    },
    {
      name: 'phone',
      testMatch: 'accessibility.spec.ts',
      // 320 pixels is also what is left of 1280 after zooming in to 400%.
      use: { ...desktop, viewport: { width: 320, height: 720 }, hasTouch: true },
      dependencies: ['uploads'],
    },
    { name: 'outages', testMatch: 'outages.spec.ts', use: desktop, dependencies: ['desktop', 'phone'] },
  ],
})
