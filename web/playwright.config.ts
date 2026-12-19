import { defineConfig, devices } from "@playwright/test";

// Browser tests run the real API and a production build of the web app together.
// Set PYTHON if `python` is not the interpreter that has the API installed.
const API_PORT = 8765;
const WEB_PORT = 3765;
const WEB_URL = `http://localhost:${WEB_PORT}`;
const python = process.env.PYTHON ?? "python";

export default defineConfig({
  testDir: "./e2e",
  // One worker: the tests share one small API server.
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  forbidOnly: !!process.env.CI,
  reporter: [["list"]],
  use: { baseURL: WEB_URL, trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    {
      command: `"${python}" -m uvicorn pokerapi.main:app --port ${API_PORT}`,
      url: `http://localhost:${API_PORT}/health`,
      env: {
        ...(process.env as Record<string, string>),
        ALLOWED_ORIGINS: WEB_URL,
        DATABASE_URL: process.env.E2E_DATABASE_URL ?? "sqlite:///./e2e.db",
        RATE_LIMIT_PER_MIN: "0",
        GAMES_PER_IP_DAY: "0",
        // The pause before a friends' table deals the next hand. It must be longer than the table
        // page's 2-second refresh, or a player can be dealt the next hand without ever seeing the
        // last one's result, which the tests check for.
        TABLE_NEXT_HAND_SECONDS: "4",
      },
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `npm run build && npm run start -- --port ${WEB_PORT}`,
      url: WEB_URL,
      env: {
        ...(process.env as Record<string, string>),
        NEXT_PUBLIC_API_URL: `http://localhost:${API_PORT}/api/v1`,
      },
      reuseExistingServer: false,
      timeout: 240_000,
    },
  ],
});
