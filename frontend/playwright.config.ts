import { defineConfig, devices } from "@playwright/test";

// The suite runs against the mock API on its own dev server: port 3100 and a
// separate build directory (.next-test). It never reuses a server that is
// already running and never touches the .next that `npm run dev` / `npm start`
// on port 3000 are serving from.
const PORT = 3100;

export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 1 : undefined,
  reporter: process.env.CI ? "github" : [["list"], ["html", { open: "never" }]],
  timeout: 60_000,
  expect: { timeout: process.env.CI ? 15_000 : 10_000 },
  use: {
    baseURL: `http://localhost:${PORT}`,
    // Local runs don't retry, so keep the trace of any failure: an
    // intermittent one is only diagnosable if it left something behind.
    trace: "retain-on-failure",
    // Full Chromium rather than the stripped-down headless shell: the resume
    // preview is a PDF in an iframe, and only the full browser has the PDF
    // viewer (the shell turns each preview into a download instead).
    channel: "chromium",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] }, testIgnore: /mobile\.spec\.ts/ },
    {
      name: "mobile",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 375, height: 812 },
        isMobile: true,
        hasTouch: true,
        deviceScaleFactor: 2,
      },
      testMatch: /(mobile|screens|a11y)\.spec\.ts/,
    },
  ],
  webServer: {
    command: `npx next dev --port ${PORT}`,
    url: `http://localhost:${PORT}/login`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: { NEXT_PUBLIC_API_BASE: "mock", NEXT_DIST_DIR: ".next-test" },
  },
});
