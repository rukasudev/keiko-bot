import { avatarUrl, type LoginClaims } from "../protocol";
import { fromBase64url, type Claims } from "../token";

export type ShareBlock = "insecure" | "unsupported" | null;

export interface Abilities {
  canShare: boolean;
  blocked: ShareBlock;
  shareSound: boolean;
  phone: boolean;
}

export interface Login {
  session: string;
  name: string;
  avatar: string | null;
  owner: boolean;
}

export interface PageFacts {
  agent: string;
  secure: boolean;
  capture: boolean;
  narrow: boolean;
}

export function abilities(page: PageFacts): Abilities {
  const mobile = /Android|iPhone|iPad|iPod|Mobile/i.test(page.agent);
  const blocked = shareBlock(mobile, page);
  const canShare = blocked === null;
  const chromium = /Chrome\/|Edg\//.test(page.agent) && !/OPR\//.test(page.agent);
  return { canShare, blocked, shareSound: canShare && chromium, phone: mobile || page.narrow };
}

export function loginOf(session: string | null, room: string, nowSeconds: number): Login | null {
  if (!session) return null;

  try {
    const claims = JSON.parse(new TextDecoder().decode(fromBase64url(session.split(".")[0] ?? ""))) as LoginClaims;
    if (claims.v !== 1 || claims.room !== room || typeof claims.name !== "string" || !(claims.exp > nowSeconds)) return null;

    return { session, name: claims.name, avatar: avatarUrl(String(claims.sub), claims.av), owner: claims.owner === true };
  } catch {
    return null;
  }
}

export function ownerLink(token: string | null, room: string, nowSeconds: number): string | null {
  if (!token) return null;

  try {
    const claims = JSON.parse(new TextDecoder().decode(fromBase64url(token.split(".")[0] ?? ""))) as Claims;
    return claims.v === 1 && claims.role === "owner" && claims.room === room && claims.exp > nowSeconds ? token : null;
  } catch {
    return null;
  }
}

function shareBlock(mobile: boolean, page: PageFacts): ShareBlock {
  if (mobile) return "unsupported";
  if (!page.secure) return "insecure";

  return page.capture ? null : "unsupported";
}

export function readStored(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function store(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {}
}

export function dropStored(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch {}
}

export function readSession(key: string): string | null {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

export function storeSession(key: string, value: string): void {
  try {
    sessionStorage.setItem(key, value);
  } catch {}
}

export function dropSession(key: string): void {
  try {
    sessionStorage.removeItem(key);
  } catch {}
}
