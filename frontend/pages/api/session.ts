// Session endpoint (decision 10). Owner: Salma.
//   GET    -> { user, role, csrf } for the current session, or 401
//   POST   -> dev login { username, password }; sets the HttpOnly session cookie (JWT stays server-side)
//   DELETE -> logout (CSRF-checked)
import type { NextApiRequest, NextApiResponse } from "next";
import { devLogin } from "@/lib/server/backend";
import { createSession, csrfOk, destroySession, getSession, sameOrigin } from "@/lib/server/session";

const USERNAME_RE = /^[a-z0-9_-]{1,32}$/;

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  res.setHeader("Cache-Control", "no-store");

  if (req.method === "GET") {
    const s = getSession(req);
    if (!s) return res.status(401).json({ code: "E_AUTH" });
    return res.status(200).json({ user: s.user, role: s.role, csrf: s.csrf });
  }

  if (req.method === "POST") {
    // No session yet, so no CSRF token: require a same-origin Origin header instead.
    if (!sameOrigin(req)) return res.status(403).json({ code: "E_AUTH" });
    const username = (req.body as { username?: unknown } | undefined)?.username;
    if (typeof username !== "string" || !USERNAME_RE.test(username)) return res.status(400).json({ code: "E_INVALID" });
    const password = (req.body as { password?: unknown }).password;
    if (typeof password !== "string" || password.length < 1 || password.length > 128) {
      return res.status(400).json({ code: "E_INVALID" });
    }
    const login = await devLogin(username, password);
    if (login === "locked") return res.status(429).json({ code: "E_RATE_LIMIT" });
    if (!login) return res.status(401).json({ code: "E_AUTH" });
    destroySession(req, res);
    const s = createSession(res, login.jwt, login.role, login.user);
    return res.status(200).json({ user: s.user, role: s.role, csrf: s.csrf });
  }

  if (req.method === "DELETE") {
    const s = getSession(req);
    if (s && !csrfOk(req, s)) return res.status(403).json({ code: "E_AUTH" });
    destroySession(req, res);
    return res.status(204).end();
  }

  res.setHeader("Allow", "GET, POST, DELETE");
  return res.status(405).json({ code: "E_INVALID" });
}
