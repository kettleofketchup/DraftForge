import { defineConfig, devices } from '@playwright/test';
import { BASE_URL } from './tests/playwright/fixtures/base-url';
import { HTML_REPORT_DIR, OUTPUT_DIR } from './tests/playwright/run-dir';

/**
 * Playwright configuration for E2E tests.
 *
 * Performance Optimizations:
 * - fullyParallel: true - Tests run in parallel within files
 * - workers: 1 by default (herodraft tests share a single draft + Redis keys)
 * - Override with --workers=2 or PLAYWRIGHT_WORKERS=2 for chromium-only runs
 * - Sharding support for CI: --shard=1/4 etc
 *
 * Projects:
 * - chromium: General E2E tests with parallel execution
 * - herodraft: Sequential execution for multi-browser draft scenarios (depends on chromium)
 * - mobile-pixel5 / mobile-iphone13: Mobile-viewport specs under e2e/mobile/.
 *   iPhone 13 forces browserName: 'chromium' so it runs in the same Docker
 *   image as the rest of the suite (no webkit install required).
 */
export default defineConfig({
  globalSetup: './tests/playwright/global-setup.ts',
  testDir: './tests/playwright',
  // Only match *.spec.ts files in e2e directory (exclude fixtures/helpers)
  testMatch: /e2e\/.*\.spec\.ts$/,
  // Ignore non-test files (fixtures, helpers, constants, types)
  testIgnore: [
    '**/fixtures/**',
    '**/helpers/**',
    '**/constants.ts',
    '**/*.d.ts',
  ],

  // Enable parallel execution by default (projects can override)
  fullyParallel: true,

  forbidOnly: !!process.env.CI,
  // Retry flaky tests: 2 in CI, 1 locally to catch timing issues early
  retries: process.env.CI ? 2 : 1,

  // Workers: Default to 1 to prevent herodraft parallel conflicts (shared draft + Redis keys).
  // Herodraft tests all use the same draft; parallel execution causes captain kick conflicts.
  // Override with --workers=2 for chromium-only runs, or via PLAYWRIGHT_WORKERS env var.
  workers: process.env.PLAYWRIGHT_WORKERS
    ? parseInt(process.env.PLAYWRIGHT_WORKERS)
    : 1,

  // Reporters: html + list locally, add github reporter in CI. The
  // health-probe reporter pings /api/healthz/ after every test and writes a
  // JSONL timeseries to the run's run-logs/ — used to correlate transient
  // first-attempt timeouts with backend pressure across the run. Output
  // locations come from tests/playwright/run-dir.ts.
  reporter: [
    ['html', { open: 'never', outputFolder: HTML_REPORT_DIR }],
    ['list'],
    ['./tests/playwright/reporters/health-probe-reporter.ts'],
    ...(process.env.CI
      ? [['github', {}] as ['github', Record<string, unknown>]]
      : []),
  ],

  use: {
    baseURL: BASE_URL,
    // Record traces for every test, keep them only when the test fails. This
    // captures the *failing* attempt itself, not just the retry — critical for
    // diagnosing first-attempt timeouts that pass on retry. (Was
    // 'on-first-retry', which gave us only the retry trace.)
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // Disable video in CI to speed up tests, retain on failure locally
    video: process.env.CI ? 'off' : 'retain-on-failure',
    ignoreHTTPSErrors: true, // For self-signed certs in dev

    // Default viewport
    viewport: { width: 1280, height: 720 },

    // Pin locale to en-US for deterministic regression assertions (without it, Playwright inherits host OS locale)
    locale: 'en-US',

    // Action timeout - 15s max for clicks/fills (faster failure than test timeout)
    actionTimeout: 15_000,
  },

  projects: [
    {
      name: 'chromium',
      // Exclude herodraft tests (run in herodraft project), mobile specs
      // (which live under e2e/mobile/ and run in the mobile-* projects),
      // events specs (run in events-sequential project — those tests
      // share a single seeded event PK from getEventsTestData and race on
      // start_roll_call / resetEventsData when workers > 1 in the same shard),
      // layout specs (layout project), dota-lobby specs
      // (dota-lobby-sequential), org-features specs
      // (org-features-sequential) and seasons specs (seasons-sequential).
      testIgnore: [
        /e2e\/herodraft\//,
        /e2e\/mobile\//,
        /e2e\/events\//,
        /e2e\/layout\//,
        /e2e\/dota-lobby\//,
        /e2e\/org-features\//,
        /e2e\/seasons\//,
      ],
      use: {
        ...devices['Desktop Chrome'],
        launchOptions: {
          // Use system chromium in Docker (set via PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH)
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          args: [
            // Container/WSL compatibility
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
    },
    {
      name: 'events-sequential',
      testMatch: /e2e\/events\/.*\.spec\.ts/,
      use: {
        ...devices['Desktop Chrome'],
        headless: true,
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          args: [
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
      // events specs share one seeded event and org (getEventsTestData), and
      // files reset them (/api/tests/events/reset/): files must not overlap.
      // fullyParallel: false only keeps a file's tests in order; workers: 1
      // runs the files one after another whatever --workers says.
      dependencies: ['chromium'],
      fullyParallel: false,
      workers: 1,
    },
    {
      name: 'dota-lobby-sequential',
      testMatch: /e2e\/dota-lobby\/.*\.spec\.ts/,
      use: {
        ...devices['Desktop Chrome'],
        headless: true,
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          args: [
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
      // The dota-lobby specs share one simulated dota_lobby and one set
      // of seeded lobby games, and each file resets them
      // (/api/tests/dota-lobby/reset/): files must not overlap, so one
      // worker runs them in order whatever --workers says.
      dependencies: ['chromium'],
      fullyParallel: false,
      workers: 1,
    },
    {
      name: 'org-features-sequential',
      testMatch: /e2e\/org-features\/.*\.spec\.ts/,
      use: {
        ...devices['Desktop Chrome'],
        headless: true,
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          args: [
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
      // Every org-features file resets the same seeded orgs, ledger and
      // promo sends (/api/tests/org-features/reset/): one worker, in order.
      dependencies: ['chromium'],
      fullyParallel: false,
      workers: 1,
    },
    {
      name: 'seasons-sequential',
      testMatch: /e2e\/seasons\/.*\.spec\.ts/,
      use: {
        ...devices['Desktop Chrome'],
        headless: true,
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          args: [
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
      // The seasons specs reset fixed-pk scenarios
      // (/api/tests/seasons/reset/): one worker, in order.
      dependencies: ['chromium'],
      fullyParallel: false,
      workers: 1,
    },
    {
      name: 'herodraft',
      testMatch: /e2e\/herodraft\/.*\.spec\.ts$/,
      use: {
        ...devices['Desktop Chrome'],
        // Always headless — visible browsers steal user focus during local
        // runs. For visual debugging, open
        // `test-results/latest/artifacts/.../trace.zip` via
        // `npx playwright show-trace` instead.
        headless: true,
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          slowMo: 0,
          args: [
            '--no-sandbox',
            '--disable-web-security',
            '--disable-features=IsolateOrigins,site-per-process',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
      // Every herodraft test key resolves to the same draft, and files reset it
      // and its Redis captain keys: one worker runs the files in order whatever
      // --workers says.
      dependencies: ['chromium'],
      fullyParallel: false,
      workers: 1,
    },
    {
      name: 'demo',
      testDir: './tests/playwright/demo',
      testMatch: /.*\.demo\.ts$/,
      use: {
        ...devices['Desktop Chrome'],
        headless: true,
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          slowMo: 100, // Slow for video recording
          args: [
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
      // Demo tests run sequentially (video recording)
      fullyParallel: false,
      // Longer timeout for demo recordings
      timeout: 300_000,
    },
    {
      // Layout overlap/clip-escape sweep. Starts at 375x667; the sweep widens the same page to
      // 1440x900 itself, so the device must not be isMobile.
      name: 'layout',
      testMatch: /e2e\/layout\/.*\.spec\.ts$/,
      use: {
        ...devices['Desktop Chrome'],
        viewport: { width: 375, height: 667 },
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          args: [
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
    },
    {
      name: 'mobile-pixel5',
      testMatch: /e2e\/mobile\/.*\.spec\.ts$/,
      use: {
        ...devices['Pixel 5'],
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          args: [
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
    },
    {
      name: 'mobile-iphone13',
      testMatch: /e2e\/mobile\/.*\.spec\.ts$/,
      use: {
        ...devices['iPhone 13'],
        // Force chromium so this runs in the same image as the rest of CI
        // (no separate webkit install). The iPhone 13 viewport, user-agent
        // string, deviceScaleFactor, and hasTouch flag still apply.
        browserName: 'chromium',
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          args: [
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
    },
    {
      name: 'mobile-iphone-se',
      testMatch: /e2e\/mobile\/.*\.spec\.ts$/,
      use: {
        // iPhone SE 375x667 — the actual width the user reported overflow at.
        ...devices['iPhone SE'],
        browserName: 'chromium',
        launchOptions: {
          executablePath:
            process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
          args: [
            '--no-sandbox',
            '--disable-gpu',
            '--disable-dev-shm-usage',
            '--disable-setuid-sandbox',
          ],
        },
      },
    },
  ],

  // Global timeout - 30s for test, but faster action timeout
  timeout: 30_000,

  // Expect timeout - 10s for assertions
  expect: {
    timeout: 10_000,
  },

  // Output directory for test artifacts
  outputDir: OUTPUT_DIR,
});
