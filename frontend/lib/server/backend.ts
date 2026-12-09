// The BFF's only path to the FastAPI backend (decision 10). Owner: Salma. Server-only.
// BACKEND_MODE=live (default) forwards to BACKEND_URL with the session's JWT.
// BACKEND_MODE=mock answers from lib/server/mock.ts so the UI can be built before the backend
// exists (plan.md Day 2). Mock mode is opt-in only and is refused when UNIGUIDE_ENV=prod.
import type { Role } from "./session";

export type BackendMode = "live" | "mock";

export function backendMode(): BackendMode {
  const mode = process.env.BACKEND_MODE ?? "live";
  if (mode === "mock") {
    if (process.env.UNIGUIDE_ENV === "prod") throw new Error("BACKEND_MODE=mock is not allowed in prod");
    return "mock";
  }
  return "live";
}

function backendUrl(): string {
  const url = process.env.BACKEND_URL;
  if (!url) throw new Error("BACKEND_URL is not set");
  return url.replace(/\/$/, "");
}

export interface BackendReply {
  status: number;
  body: unknown;
}

/** Call the backend with the caller's JWT. Never forwards browser headers or cookies. */
export async function callBackend(
  method: "GET" | "POST",
  path: string,
  jwt: string | null,
  body?: unknown,
): Promise<BackendReply> {
  const headers: Record<string, string> = { accept: "application/json" };
  if (jwt) headers.authorization = `Bearer ${jwt}`;
  if (body !== undefined) headers["content-type"] = "application/json";
  try {
    const r = await fetch(`${backendUrl()}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      redirect: "error",
      signal: AbortSignal.timeout(270_000),   // longer than the backend's 240 s worker timeout (Q-LLM on CPU)
    });
    const text = await r.text();
    let parsed: unknown;
    try {
      parsed = text ? JSON.parse(text) : {};
    } catch {
      parsed = { code: "E_UPSTREAM" };
    }
    return { status: r.status, body: parsed };
  } catch {
    return { status: 502, body: { code: "E_UPSTREAM" } };
  }
}

export interface LoginResult {
  jwt: string;
  role: Role;
  user: string;
}

const ROLES: readonly Role[] = ["student", "advisor", "admin"];

/** Dev SSO login (IMPLEMENTATION.md §6.7, owner of the issuer: Mikhael). null on a wrong user or password,
 *  "locked" after too many failures for that username. */
export async function devLogin(username: string, password: string): Promise<LoginResult | "locked" | null> {
  if (backendMode() === "mock") {
    const { mockLogin } = await import("./mock");
    return mockLogin(username, password);
  }
  const r = await callBackend("POST", "/v1/auth/dev-login", null, { username, password });
  if (r.status === 429) return "locked";
  const b = r.body as { access_token?: unknown; role?: unknown; user?: unknown };
  if (r.status !== 200 || typeof b.access_token !== "string" || typeof b.user !== "string") return null;
  if (!ROLES.includes(b.role as Role)) return null;
  return { jwt: b.access_token, role: b.role as Role, user: b.user };
}
