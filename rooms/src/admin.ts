import type { Env } from "./env";
import { ROOM_ID } from "./protocol";
import { checkSignature } from "./report";

const BODY_MAX = 64 * 1024;

export async function admin(request: Request, env: Env): Promise<Response> {
  if (request.method !== "POST") return json(405, { error: "method" });

  const secret = env.ROOMS_SECRET;
  if (!secret) return json(503, { error: "no_secret" });

  const body = await request.text();
  if (body.length > BODY_MAX) return json(413, { error: "too_big" });

  const signed = await checkSignature(
    secret,
    request.headers.get("Keiko-Rooms-Timestamp"),
    body,
    request.headers.get("Keiko-Rooms-Signature"),
    Math.floor(Date.now() / 1000),
  );
  if (!signed) return json(403, { error: "signature" });

  let input: Record<string, unknown>;
  try {
    input = JSON.parse(body) as Record<string, unknown>;
  } catch {
    return json(400, { error: "json" });
  }
  if (!input || typeof input !== "object" || typeof input.op !== "string") return json(400, { error: "op" });
  if (typeof input.room !== "string" || !ROOM_ID.test(input.room)) return json(400, { error: "room" });

  const stub = env.ROOM.get(env.ROOM.idFromName(input.room));
  const answer = await stub.admin(input);
  return new Response(answer.body, {
    status: answer.status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

export function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}
