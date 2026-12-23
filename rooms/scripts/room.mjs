import { createHmac, randomBytes } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const base = (process.env.ROOMS_URL || "http://localhost:8787").replace(/\/$/, "");
const secret = process.env.ROOMS_SECRET || secretFromDevVars();
const option = (name, fallback) => process.argv.find((arg) => arg.startsWith(`--${name}=`))?.slice(name.length + 3) ?? fallback;

const alphabet = "abcdefghijklmnopqrstuvwxyz234567";
const room = [...randomBytes(12)].map((byte) => alphabet[byte % 32]).join("");
const now = Math.floor(Date.now() / 1000);
const hours = Number(option("hours", "6"));
const owner = { id: "1400000000000000004", name: option("owner", "Ana") };
const body = JSON.stringify({
  op: "create",
  room,
  owner,
  server: { name: option("server", "Servidor de teste"), icon: null },
  g: "1100000000000000002",
  ch: "1200000000000000003",
  lc: option("lc", "pt-br"),
  plan: "free",
  limits: { viewers: 10, quality: "1080p60", hours: 6 },
  expires_at: now + Math.round(hours * 3600),
  password: option("password", null),
  access: option("access", "approval"),
  seats: Number(option("seats", "10")),
  subject: option("subject", null),
});
const timestamp = String(now);
const response = await fetch(`${base}/api/admin`, {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    "Keiko-Rooms-Timestamp": timestamp,
    "Keiko-Rooms-Signature": `sha256=${createHmac("sha256", secret).update(`${timestamp}.${body}`).digest("hex")}`,
  },
  body,
});
if (response.status !== 201) {
  console.error(`The service answered ${response.status}: ${await response.text()}`);
  process.exit(1);
}
const token = (role, sub, name) => {
  const claims = Buffer.from(JSON.stringify({ v: 1, room, role, sub, name, iat: now, exp: now + 7 * 3600 })).toString("base64url");
  return `${claims}.${createHmac("sha256", secret).update(`room.v1.${claims}`).digest("base64url")}`;
};
console.log(`Room ${room} is open until ${new Date((now + hours * 3600) * 1000).toLocaleTimeString()}.`);
console.log(`Owner (share from this one):  ${base}/${room}#t=${token("owner", owner.id, owner.name)}`);
console.log(`Public link (asks to come in): ${base}/${room}`);
console.log(`Personal link for Bia:        ${base}/${room}#t=${token("guest", "1500000000000000005", "Bia")}`);

function secretFromDevVars() {
  const file = join(root, ".dev.vars");
  if (!existsSync(file)) return "local-dev-only";
  const line = readFileSync(file, "utf8").split("\n").find((entry) => entry.startsWith("ROOMS_SECRET="));
  return line ? line.slice("ROOMS_SECRET=".length).trim() : "local-dev-only";
}
