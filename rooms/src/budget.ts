import { DurableObject } from "cloudflare:workers";
import { log, type Env } from "./env";
import { kept, revokeAll, turnKey, type Credential } from "./turn";

export const GIGABYTE = 1_000_000_000;

export interface BudgetState {
  month: string;
  bytes: number;
  credentials: Credential[];
  revoked: boolean;
  logged: number;
}

export interface Usage {
  month: string;
  gb: number;
  cap_gb: number;
  revoked: boolean;
}

export function monthOf(milliseconds: number): string {
  return new Date(milliseconds).toISOString().slice(0, 7);
}

export function turnBudget(env: Env): DurableObjectStub<TurnBudget> {
  return env.BUDGET.get(env.BUDGET.idFromName("turn-budget"));
}

export class TurnBudget extends DurableObject<Env> {
  clock: () => number = () => Date.now();

  async allow(): Promise<boolean> {
    const state = await this.current();
    return !state.revoked && state.bytes < this.capBytes();
  }

  async add(bytes: number): Promise<Usage> {
    const state = await this.current();
    if (Number.isFinite(bytes) && bytes > 0) state.bytes += bytes;
    const wasRevoked = state.revoked;
    this.crossThresholds(state);
    await this.ctx.storage.put("budget", state);
    if (state.revoked && !wasRevoked) await this.revoke(state, state.credentials);
    return this.usage();
  }

  async minted(username: string, seconds: number): Promise<boolean> {
    const state = await this.current();
    const credential = { username, until: this.clock() + seconds * 1000 };
    state.credentials = kept(state.credentials, credential, this.clock());
    await this.ctx.storage.put("budget", state);
    if (state.revoked) await this.revoke(state, [credential]);
    return !state.revoked;
  }

  async usage(): Promise<Usage> {
    return this.usageOf(await this.current());
  }

  private async current(): Promise<BudgetState> {
    const month = monthOf(this.clock());
    const stored = await this.ctx.storage.get<BudgetState>("budget");
    const fresh = { month, bytes: 0, credentials: [], revoked: false, logged: 0 };
    return stored?.month === month ? { ...fresh, ...stored } : fresh;
  }

  private crossThresholds(state: BudgetState): void {
    const cap = this.capBytes();
    const revokeAt = cap * (Number(this.env.TURN_REVOKE_AT) || 1.1);
    const gb = state.bytes / GIGABYTE;
    if (state.logged < 1 && state.bytes >= cap * 0.8) {
      state.logged = 1;
      log("turn.budget_80", { gb });
    }
    if (state.logged < 2 && state.bytes >= cap) {
      state.logged = 2;
      log("turn.budget_cap", { gb });
    }
    if (!state.revoked && state.bytes >= revokeAt) {
      state.revoked = true;
      state.logged = 3;
    }
  }

  private async revoke({ bytes }: BudgetState, credentials: Credential[]): Promise<void> {
    const key = turnKey(this.env);
    const live = credentials.filter(({ until }) => until > this.clock());
    const failed = key ? await revokeAll(key, live) : 0;
    log("turn.budget_revoked", { gb: bytes / GIGABYTE, credentials: live.length, failed });
  }

  private capBytes(): number {
    return (Number(this.env.TURN_CAP_GB) || 500) * GIGABYTE;
  }

  private usageOf(state: BudgetState): Usage {
    return {
      month: state.month,
      gb: Math.round((state.bytes / GIGABYTE) * 100) / 100,
      cap_gb: Number(this.env.TURN_CAP_GB) || 500,
      revoked: state.revoked,
    };
  }
}
