// BFF proxy (decision 10). Owner: Salma.
// Order of checks: allow-listed route -> session -> role -> CSRF (every POST) -> body shape -> backend.
// The browser never sees the JWT; backend errors come back as fixed codes only (C-11).
import type { NextApiRequest, NextApiResponse } from "next";
import { backendMode, callBackend } from "@/lib/server/backend";
import { matchRoute } from "@/lib/server/routes";
import { csrfOk, getSession } from "@/lib/server/session";

export const config = { api: { bodyParser: { sizeLimit: "3mb" } } };

const CODE_RE = /^(OK|E_[A-Z_]{2,30})$/;

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  res.setHeader("Cache-Control", "no-store");
  const parts = req.query.path;
  const path = Array.isArray(parts) ? parts.join("/") : "";
  const hit = matchRoute(req.method ?? "", path);
  if (!hit) return res.status(404).json({ code: "E_NOT_FOUND" });

  const session = getSession(req);
  if (!session) return res.status(401).json({ code: "E_AUTH" });
  if (!hit.route.roles.includes(session.role)) return res.status(403).json({ code: "E_DENIED" });
  if (hit.route.method === "POST") {
    if (!csrfOk(req, session)) return res.status(403).json({ code: "E_AUTH" });
    if (hit.route.validate && !hit.route.validate(req.body)) return res.status(400).json({ code: "E_INVALID" });
  }

  const backendPath = hit.route.backend(hit.match);
  const body = hit.route.method === "POST" ? req.body : undefined;
  const reply = backendMode() === "mock"
    ? (await import("@/lib/server/mock")).mockCall(hit.route.method, backendPath, session.jwt, body)
    : await callBackend(hit.route.method, backendPath, session.jwt, body);

  if (reply.status >= 500) {
    // Never pass backend error bodies through beyond a fixed code.
    const code = (reply.body as { code?: unknown })?.code;
    return res.status(reply.status).json({ code: typeof code === "string" && CODE_RE.test(code) ? code : "E_INTERNAL" });
  }
  return res.status(reply.status).json(reply.body);
}
