import { defineConfig, devices } from "@playwright/test";

/**
 * Browser tests against a running stack (`make stack-up`). Users and their password come from the
 * local Keycloak realm (synthetic demo data): set E2E_PASSWORD to SCAI_KEYCLOAK_DEV_USER_PASSWORD.
 * `make test-e2e` does this from .env.
 */
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

export default defineConfig({
  testDir: "./specs",
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  timeout: 60_000,
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // Locally, E2E_CHANNEL=chrome uses the installed Google Chrome instead of a downloaded build.
    ...(process.env.E2E_CHANNEL ? { channel: process.env.E2E_CHANNEL } : {}),
  },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
      dependencies: ["setup"],
    },
  ],
});
