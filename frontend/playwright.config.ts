import { defineConfig } from "@playwright/test";

const browserName = (process.env.PLAYWRIGHT_BROWSER || "chromium") as "chromium" | "firefox" | "webkit";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: {
    timeout: 10_000,
  },
  reporter: [["list"]],
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:8000",
    browserName,
    ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}),
    ...(browserName === "firefox"
      ? {
          launchOptions: {
            firefoxUserPrefs: {
              "layers.acceleration.disabled": true,
              "gfx.webrender.software": true,
            },
          },
        }
      : {}),
    headless: true,
    viewport: { width: 1440, height: 900 },
    trace: "off",
    screenshot: "off",
  },
});
