import { DurableObject } from "cloudflare:workers";
import type { Env } from "./env";

export const RENEW_EVERY = 60_000;
export const LEASE_FOR = 3 * RENEW_EVERY;
export const COUNT_FOR = 15_000;

let counted: { at: number; body: string } | null = null;

export class SharingCount extends DurableObject<Env> {
  clock: () => number = () => Date.now();

  async live(room: string): Promise<void> {
    const leases = await this.leases();
    leases[room] = this.clock() + LEASE_FOR;
    await this.ctx.storage.put("leases", leases);
  }

  async stopped(room: string): Promise<void> {
    const leases = await this.leases();
    if (!(room in leases)) return;

    delete leases[room];
    await this.ctx.storage.put("leases", leases);
  }

  async count(): Promise<number> {
    const leases = await this.leases();
    const stored = Object.keys(leases).length;
    const now = this.clock();
    for (const [room, until] of Object.entries(leases)) if (until <= now) delete leases[room];
    const live = Object.keys(leases).length;
    if (live !== stored) await this.ctx.storage.put("leases", leases);
    return live;
  }

  private async leases(): Promise<Record<string, number>> {
    return (await this.ctx.storage.get<Record<string, number>>("leases")) ?? {};
  }
}

export function sharingCounter(env: Env): DurableObjectStub<SharingCount> {
  return env.SHARING.get(env.SHARING.idFromName("sharing"));
}

export async function sharingNow(env: Env): Promise<Response> {
  const now = Date.now();
  if (!counted || now - counted.at >= COUNT_FOR) counted = { at: now, body: JSON.stringify(await sharingCounter(env).count()) };
  return new Response(counted.body, {
    headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${COUNT_FOR / 1000}` },
  });
}
