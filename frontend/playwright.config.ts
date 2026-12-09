import { defineConfig, devices } from "@playwright/test";

// The smoke test runs against a production build, with the API mocked in the browser,
// so it needs neither the backend nor GitHub.
export default defineConfig({
  testDir: "e2e",
  testIgnore: process.env.SCREENSHOTS ? [] : ["screenshots.spec.ts"],
  timeout: 60_000,
  use: { baseURL: process.env.SCREENSHOTS ? "http://localhost:3000" : "http://localhost:3100", ...devices["Desktop Chrome"] },
  webServer: process.env.SCREENSHOTS
    ? undefined
    : {
        // Standalone output: static files are copied next to the server, as in the Docker image.
        command:
          "npm run build && cp -r .next/static .next/standalone/.next/ && HOSTNAME=127.0.0.1 PORT=3100 node .next/standalone/server.js",
        url: "http://127.0.0.1:3100",
        timeout: 240_000,
        reuseExistingServer: false,
      },
});
