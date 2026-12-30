import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./browser-tests",
  use: { baseURL: "http://127.0.0.1:3000", viewport: { width: 1360, height: 900 }, browserName: "chromium" },
  webServer: { command: "npm run start", url: "http://127.0.0.1:3000", reuseExistingServer: false, timeout: 120000 },
  outputDir: "test-results",
});
