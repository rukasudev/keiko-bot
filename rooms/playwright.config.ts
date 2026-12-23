import { defineConfig } from "@playwright/test";

const PORT = Number(process.env.ROOMS_E2E_PORT ?? 8788);
const TOOLS_PORT = PORT + 3;

function server(port: number, state: string, vars: string[] = []) {
  return {
    command: [
      "npx wrangler dev",
      `--port ${port} --ip 127.0.0.1 --inspector-port ${port + 100}`,
      `--persist-to .wrangler/${state}-${PORT}`,
      "--var ICE_SERVERS:none",
      `--var BOT_WEBHOOK_URL:http://127.0.0.1:${PORT + 1}/v1/webhooks`,
      "--var UPDATE_SECONDS:1",
      "--var ROOMS_SECRET:local-dev-only",
      "--var DISCORD_CLIENT_ID:1300000000000000001",
      "--var DISCORD_CLIENT_SECRET:e2e-client-secret",
      `--var DISCORD_REDIRECT_URI:http://127.0.0.1:${port}/auth/discord/callback`,
      `--var DISCORD_URL:http://127.0.0.1:${PORT + 2}`,
      ...vars,
    ].join(" "),
    url: `http://127.0.0.1:${port}/healthz`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: { WRANGLER_SEND_METRICS: "false", WRANGLER_LOG_PATH: ".wrangler/logs" },
  };
}

export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  workers: 1,
  fullyParallel: false,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    launchOptions: {
      args: [
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        "--auto-select-desktop-capture-source=Entire screen",
        "--auto-accept-this-tab-capture",
        "--autoplay-policy=no-user-gesture-required",
      ],
    },
  },
  webServer: [server(PORT, "e2e-state"), server(TOOLS_PORT, "e2e-tools-state", ["--var TEST_TOOLS:1"])],
});
