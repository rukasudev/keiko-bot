import { admin, json } from "./admin";
import { discordOf, finishLogin, startLogin } from "./discord";
import { testTools, type Env } from "./env";
import { sharingNow } from "./sharing";

export { Room } from "./room";
export { TurnBudget } from "./budget";
export { SharingCount } from "./sharing";

const SOCKET = /^\/api\/rooms\/([a-z2-7]{12})\/socket$/;
const FACE = /^\/api\/rooms\/([a-z2-7]{12})$/;

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname === "/healthz") return new Response("ok", { headers: { "Cache-Control": "no-store" } });
    if (url.pathname === "/api/admin") return admin(request, env);
    if (url.pathname === "/auth/discord") return startLogin(request, env);
    if (url.pathname === "/auth/discord/callback") return finishLogin(request, env);
    if (url.pathname === "/api/sharing" && request.method === "GET") return sharingNow(env);

    const socket = url.pathname.match(SOCKET);
    if (socket) return openSocket(request, env, socket[1]!);

    const face = url.pathname.match(FACE);
    if (face && request.method === "GET") {
      const answer = await env.ROOM.get(env.ROOM.idFromName(face[1]!)).face();
      return answer ? json(200, { ...answer, discord: discordOf(env) !== null, tests: testTools(env) }) : json(404, { error: "gone" });
    }
    if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/auth/")) return json(404, { error: "not_found" });

    return env.ASSETS.fetch(request);
  },
} satisfies ExportedHandler<Env>;

function openSocket(request: Request, env: Env, room: string): Promise<Response> | Response {
  if (request.headers.get("Upgrade")?.toLowerCase() !== "websocket") return new Response("Expected a WebSocket", { status: 426 });
  if (!sameOrigin(request)) return new Response("Forbidden", { status: 403 });

  return env.ROOM.get(env.ROOM.idFromName(room)).fetch(request);
}

function sameOrigin(request: Request): boolean {
  const origin = request.headers.get("Origin");
  if (!origin) return false;

  let host: string;
  try {
    host = new URL(origin).host;
  } catch {
    return false;
  }
  return host === new URL(request.url).host || host === request.headers.get("Host");
}
