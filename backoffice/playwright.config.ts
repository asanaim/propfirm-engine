import { defineConfig, devices } from "@playwright/test";

// The browser pass over every Office screen (e2e/, D-15.63). It needs the
// platform running with the demo data, as the weekly CI run starts it:
//   docker compose --profile platform up -d --build --wait
//   docker compose --profile platform run --rm demo-seed
//   npx playwright install chromium && npm run e2e
export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 15 * 60_000,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5174",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
