import { defineConfig } from "@playwright/test";
const baseURL = "http://127.0.0.1:18412";
export default defineConfig({
  testDir: "browser",
  timeout: 90000,
  expect: { timeout: 25000 },
  workers: 1,
  use: { baseURL, trace: "retain-on-failure", reducedMotion: "reduce" },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 1010 } } },
    {
      name: "phone",
      use: {
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
  ],
  webServer: {
    command: "uv run --frozen uvicorn serve:app --host 127.0.0.1 --port 18412",
    url: baseURL + "/health",
    timeout: 120000,
    reuseExistingServer: false,
  },
});
