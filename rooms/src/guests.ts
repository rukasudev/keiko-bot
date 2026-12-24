import { MAX_ASKS, randomId } from "./protocol";

export interface Face {
  name: string;
  avatar: string | null;
}

export interface Ask extends Face {
  ids: string[];
  ticket: string;
  since: number;
  invited: boolean;
}

export interface Seat extends Face {
  ids: string[];
  signed?: number;
}

export interface Guest {
  asks: number;
  removed: boolean;
  admitted: boolean;
  ask: Ask | null;
  seat: Seat | null;
}

const KEY_LENGTH = 24;
const KEY = new RegExp(`^[a-z2-7]{${KEY_LENGTH}}$`);
const PUT_MAX = 128;

export const newKey = (): string => randomId(KEY_LENGTH);

export class Guests {
  private held = new Map<string, Guest>();
  private changed = new Set<string>();

  constructor(private readonly storage: DurableObjectStorage) {}

  async known(key: unknown): Promise<string | null> {
    if (typeof key !== "string" || !KEY.test(key)) return null;
    return this.held.has(key) || (await this.storage.get(`guest:${key}`)) ? key : null;
  }

  async mayEnter(id: string, linkHolds: boolean): Promise<boolean> {
    const { removed, admitted } = await this.of(id);
    return !removed && (admitted || linkHolds);
  }

  async spent(ids: string[]): Promise<boolean> {
    return (await this.of(ids[0]!)).asks >= MAX_ASKS;
  }

  async seatOf(key: string | null, sub: string | null): Promise<Seat | null> {
    const seat = key ? (await this.of(key)).seat : null;
    return seat && (!sub || seat.ids[0] === sub) ? seat : null;
  }

  async askOf(ids: string[], oldest: number): Promise<Ask | null> {
    const { ask } = await this.of(ids.at(-1)!);
    if (!ask || !continues(ask, ids)) return null;
    if (ask.since > oldest) return ask;

    await this.giveBack(ask.ids);
    return null;
  }

  async ask(ask: Ask): Promise<boolean> {
    const guests = await this.all(ask.ids);
    const browser = guests.at(-1)!;
    if (guests[0]!.asks >= MAX_ASKS || (browser.ask && continues(browser.ask, ask.ids))) return false;

    for (const guest of guests) guest.asks += 1;
    browser.ask = ask;
    this.touch(ask.ids);
    return true;
  }

  async close(ids: string[]): Promise<void> {
    (await this.of(ids.at(-1)!)).ask = null;
    this.touch(ids);
  }

  async giveBack(ids: string[]): Promise<void> {
    for (const guest of await this.all(ids)) guest.asks = Math.max(0, guest.asks - 1);
    await this.close(ids);
  }

  async admit(ids: string[], face: Face): Promise<void> {
    for (const guest of await this.all(ids)) Object.assign(guest, { asks: 0, removed: false, admitted: true });
    await this.sit(ids, face);
  }

  async sit(ids: string[], { name, avatar }: Face, signed?: number): Promise<void> {
    Object.assign(await this.of(ids.at(-1)!), { ask: null, seat: { ids, name, avatar, signed } });
    this.touch(ids);
  }

  async remove(ids: string[]): Promise<void> {
    for (const guest of await this.all(ids)) Object.assign(guest, { removed: true, admitted: false, seat: null });
    this.touch(ids);
  }

  async pardon(sub: string): Promise<void> {
    const guest = await this.of(sub);
    if (!guest.asks && !guest.removed) return;

    Object.assign(guest, { asks: 0, removed: false });
    this.touch([sub]);
  }

  async save(): Promise<void> {
    const ids = [...this.changed];
    this.changed.clear();
    for (let from = 0; from < ids.length; from += PUT_MAX) {
      await this.storage.put(Object.fromEntries(ids.slice(from, from + PUT_MAX).map((id) => [`guest:${id}`, this.held.get(id)])));
    }
  }

  private all(ids: string[]): Promise<Guest[]> {
    return Promise.all(ids.map((id) => this.of(id)));
  }

  private async of(id: string): Promise<Guest> {
    const stored = this.held.get(id) ?? (await this.storage.get<Guest>(`guest:${id}`));
    const guest = this.held.get(id) ?? stored ?? { asks: 0, removed: false, admitted: false, ask: null, seat: null };
    this.held.set(id, guest);
    return guest;
  }

  private touch(ids: string[]): void {
    for (const id of ids) this.changed.add(id);
  }
}

function continues(ask: Ask, ids: string[]): boolean {
  return ids.length === 1 || ask.ids[0] === ids[0];
}
