// Browser-side helpers. Owner: Salma.
// The browser only ever talks to this BFF (connect-src 'self'). Every POST carries the session's
// CSRF token in a header; cookies are HttpOnly so script can't read the session id.
import { useRouter } from "next/router";
import { useCallback, useEffect, useState } from "react";
import type { Role, SessionInfo } from "./api-types";

export interface ApiResult<T> {
  ok: boolean;
  status: number;
  data: T | null;
  code: string | undefined;
}

export async function api<T>(method: "GET" | "POST" | "DELETE", path: string, csrf?: string, body?: unknown): Promise<ApiResult<T>> {
  const headers: Record<string, string> = { accept: "application/json" };
  if (csrf) headers["x-csrf-token"] = csrf;
  if (body !== undefined) headers["content-type"] = "application/json";
  let r: Response;
  try {
    r = await fetch(`/api/${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    return { ok: false, status: 0, data: null, code: "E_UPSTREAM" };
  }
  let json: unknown = null;
  if (r.status !== 204) {
    try {
      json = await r.json();
    } catch {
      json = null;
    }
  }
  const code = (json as { code?: unknown } | null)?.code;
  return { ok: r.ok, status: r.status, data: r.ok ? (json as T) : null, code: typeof code === "string" ? code : undefined };
}

/** Loads the session; sends the user to /login if there is none or the role doesn't fit the page. */
export function useSession(roles?: readonly Role[]): SessionInfo | null {
  const router = useRouter();
  const [session, setSession] = useState<SessionInfo | null>(null);
  useEffect(() => {
    let live = true;
    api<SessionInfo>("GET", "session").then((r) => {
      if (!live) return;
      if (!r.ok || !r.data) {
        void router.replace("/login");
      } else if (roles && !roles.includes(r.data.role)) {
        void router.replace(homeFor(r.data.role));
      } else {
        setSession(r.data);
      }
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return session;
}

export function homeFor(role: Role): string {
  return role === "student" ? "/chat" : role === "advisor" ? "/advisor" : "/admin";
}

/** Small polling/reload helper for list pages. */
export function useLoader<T>(load: () => Promise<ApiResult<T>>, enabled: boolean) {
  const [result, setResult] = useState<ApiResult<T> | null>(null);
  const reload = useCallback(async () => setResult(await load()), [load]);
  useEffect(() => {
    if (enabled) void reload();
  }, [enabled, reload]);
  return { result, reload };
}
