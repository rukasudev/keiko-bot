import { cloudflareTest } from "@cloudflare/vitest-plugin";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [
    cloudflareTest({
      wrangler: { configPath: "./wrangler.toml" },
      miniflare: {
        outboundService: () => new Response(null, { status: 204 }),
        bindings: {
          ROOMS_SECRET: "local-dev-only",
          BOT_WEBHOOK_URL: "http://bot.test/v1/webhooks",
          UPDATE_SECONDS: "15",
          KNOCK_SECONDS: "600",
          IDLE_SECONDS: "900",
          IDLE_WARNING_SECONDS: "300",
          EMPTY_SECONDS: "600",
          ICE_SERVERS: "",
          TURN_KEY_ID: "",
          TURN_KEY_API_TOKEN: "",
        },
      },
    }),
  ],
  test: {
    include: ["test/**/*.test.ts"],
  },
});
