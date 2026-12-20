import { defineConfig, devices } from "@playwright/test";

// Starts the real backend (`ledgerline ui`) serving the built app, with a known token for the test,
// and a demo server that needs sign-in for the Connections test.
const PORT = Number(process.env.LEDGERLINE_E2E_PORT ?? 8781);
const PROTECTED_PORT = Number(process.env.LEDGERLINE_E2E_PROTECTED_PORT ?? 8782);
export const TOKEN = "playwright-test-token";
export const PROTECTED_URL = `http://127.0.0.1:${PROTECTED_PORT}/mcp`;

// The UI runs with a throwaway HOME (connections.json, digest key, rulebook archive) and an in-memory
// keychain, so a test run never touches your real keychain or ~/.ledgerline.
const ISOLATED = [
  'HOME="$(mktemp -d)"',
  "PYTHONPATH=.",
  "PYTHON_KEYRING_BACKEND=tests.memory_keyring.MemoryKeyring",
  `LEDGERLINE_UI_TOKEN=${TOKEN}`,
].join(" ");

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 30_000 },
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `cd .. && ${ISOLATED} .venv/bin/ledgerline ui --port ${PORT} --no-browser`,
      url: `http://127.0.0.1:${PORT}/api/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `cd .. && .venv/bin/demo-protected --http 127.0.0.1:${PROTECTED_PORT} --account alice@example.com`,
      url: `http://127.0.0.1:${PROTECTED_PORT}/.well-known/oauth-authorization-server`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
