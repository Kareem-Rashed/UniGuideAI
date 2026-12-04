// BFF session store (decision 10, DV-01; C-01 for T-03, C-04 for T-02). Owner: Salma.
// The browser holds only an opaque, HMAC-signed session id in an HttpOnly SameSite=Strict cookie.
// The JWT, role and CSRF token stay on this server. Server-only: never import from a page component.
//
// Limitation (documented in the system card): the store is in process memory, so sessions end when
// the frontend container restarts and the BFF cannot run as more than one replica.
import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import type { IncomingMessage, ServerResponse } from "node:http";

export type Role = "student" | "advisor" | "admin";

export interface Session {
  id: string;
  jwt: string;       // never sent to the browser
  role: Role;
  user: string;      // display name / subject from the verified token, never from user input
  csrf: string;
  expiresAt: number; // epoch ms; matches the 30-minute JWT lifetime (IMPLEMENTATION.md §6.7)
}

export const COOKIE = "ug_sid";
export const SESSION_TTL_MS = 30 * 60 * 1000;

// On globalThis so every API route bundle (and dev hot reloads) share one store.
const g = globalThis as typeof globalThis & { __ugSessions?: Map<string, Session> };
const store = (g.__ugSessions ??= new Map<string, Session>());

function secret(): Buffer {
  const s = process.env.SESSION_SECRET;
  if (!s || s === "change-me" || s.length < 32) {
    // Fail closed: no sessions without a real secret (`make env` generates one).
    throw new Error("SESSION_SECRET is missing or too short");
  }
  return Buffer.from(s, "utf8");
}

function sign(id: string): string {
  return createHmac("sha256", secret()).update(id).digest("base64url");
}

function safeEqual(a: string, b: string): boolean {
  const x = Buffer.from(a);
  const y = Buffer.from(b);
  return x.length === y.length && timingSafeEqual(x, y);
}

function readCookie(req: IncomingMessage): string | undefined {
  const header = req.headers.cookie;
  if (!header) return undefined;
  for (const part of header.split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === COOKIE) return v.join("=");
  }
  return undefined;
}

function setCookie(res: ServerResponse, value: string, maxAgeSec: number) {
  const secure = process.env.NODE_ENV === "production" && process.env.COOKIE_INSECURE !== "1" ? "; Secure" : "";
  res.setHeader("Set-Cookie", `${COOKIE}=${value}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${maxAgeSec}${secure}`);
}

function sweep(now: number) {
  for (const [id, s] of store) if (s.expiresAt <= now) store.delete(id);
}

export function createSession(res: ServerResponse, jwt: string, role: Role, user: string): Session {
  const now = Date.now();
  sweep(now);
  const session: Session = {
    id: randomBytes(32).toString("base64url"),
    jwt,
    role,
    user,
    csrf: randomBytes(32).toString("base64url"),
    expiresAt: now + SESSION_TTL_MS,
  };
  store.set(session.id, session);
  setCookie(res, `${session.id}.${sign(session.id)}`, SESSION_TTL_MS / 1000);
  return session;
}

export function getSession(req: IncomingMessage): Session | undefined {
  const raw = readCookie(req);
  if (!raw) return undefined;
  const [id, mac] = raw.split(".");
  if (!id || !mac || !safeEqual(mac, sign(id))) return undefined;
  const session = store.get(id);
  if (!session) return undefined;
  if (session.expiresAt <= Date.now()) {
    store.delete(id);
    return undefined;
  }
  return session;
}

export function destroySession(req: IncomingMessage, res: ServerResponse) {
  const s = getSession(req);
  if (s) store.delete(s.id);
  setCookie(res, "", 0);
}

/** True only when the Origin header is present and names this host. */
export function sameOrigin(req: IncomingMessage): boolean {
  const origin = req.headers.origin;
  const host = req.headers.host;
  if (!origin || !host) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

/** CSRF check for every state-changing request: same-origin Origin header + per-session token. */
export function csrfOk(req: IncomingMessage, session: Session): boolean {
  if (!sameOrigin(req)) return false;
  const token = req.headers["x-csrf-token"];
  return typeof token === "string" && safeEqual(token, session.csrf);
}
