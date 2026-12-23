import { spawn } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { networkInterfaces } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const port = Number(process.env.PORT || 8787);
const tunnel = process.argv.includes("--tunnel") || process.env.TUNNEL === "1";
const env = { ...process.env, WRANGLER_SEND_METRICS: "false", WRANGLER_LOG_PATH: join(root, ".wrangler", "logs") };

if (!existsSync(join(root, ".dev.vars"))) {
  copyFileSync(join(root, ".dev.vars.example"), join(root, ".dev.vars"));
  console.log("Created rooms/.dev.vars from .dev.vars.example.");
}
mkdirSync(env.WRANGLER_LOG_PATH, { recursive: true });

const lan = Object.values(networkInterfaces())
  .flat()
  .filter((address) => address && address.family === "IPv4" && !address.internal)
  .map((address) => `http://${address.address}:${port}`);

const wrangler = spawn("npx", ["wrangler", "dev", "--port", String(port), "--ip", "0.0.0.0", "--var", "TEST_TOOLS:1"], { cwd: root, env, stdio: ["inherit", "pipe", "inherit"] });
let announced = false;
wrangler.stdout.on("data", (chunk) => {
  process.stdout.write(chunk);
  if (!announced && /Ready on/.test(String(chunk))) {
    announced = true;
    if (tunnel) openTunnel();
    else announce(`http://localhost:${port}`);
  }
});
wrangler.on("exit", (code) => process.exit(code ?? 0));
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => wrangler.kill(signal));

function announce(url) {
  const lines = [
    "",
    `Rooms service on ${url} (local Durable Objects, no TURN).`,
    ...(lan.length && !tunnel ? [`Other computers on this network: ${lan.join(", ")} (watching only: sharing needs localhost or https).`] : []),
    "Test tools on (TEST_TOOLS=1): Configurações ends with Testes, the idle warning and the slow connection notice on demand.",
    "In the bot's .env, set:",
    `  ROOMS_URL=${url}`,
    "  ROOMS_SECRET=local-dev-only",
    "  RUN_LOCAL_WEBHOOK_API=true",
    "Then, in another terminal: make run",
    `Without the bot: ROOMS_URL=${url} make rooms-room`,
    "",
  ];
  console.log(lines.join("\n"));
}

function openTunnel() {
  const command = process.env.CLOUDFLARED || "cloudflared";
  const args = ["tunnel", "--no-autoupdate", "--url", `http://localhost:${port}`];
  let child = spawn(command, args, { env, stdio: ["ignore", "pipe", "pipe"] });
  child.on("error", () => {
    child = spawn("npx", ["--yes", "cloudflared@0.9.0", ...args], { env, stdio: ["ignore", "pipe", "pipe"] });
    watch(child);
  });
  watch(child);
}

function watch(child) {
  let url = null;
  let announcedTunnel = false;
  const read = (chunk) => {
    const text = String(chunk);
    url ??= text.match(/https:\/\/[a-z0-9-]+\.trycloudflare\.com/)?.[0] ?? null;
    if (url && !announcedTunnel && /Registered tunnel connection/.test(text)) {
      announcedTunnel = true;
      announce(url);
    }
  };
  child.stdout.on("data", read);
  child.stderr.on("data", read);
  const slow = setTimeout(() => {
    if (!announcedTunnel) console.log("The tunnel has not connected after 60 s. Check the network or DNS, or use the LAN addresses.");
  }, 60_000);
  child.on("exit", (code) => {
    clearTimeout(slow);
    if (!announcedTunnel) console.log(`The tunnel stopped (code ${code}). Install cloudflared (brew install cloudflared) and try again.`);
  });
  process.on("exit", () => child.kill());
}
