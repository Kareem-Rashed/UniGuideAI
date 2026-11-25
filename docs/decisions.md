# Architectural decisions

Team-level decisions. Do not change an entry alone; changes need team agreement. Open items are tracked in `IMPLEMENTATION.md` §11.

| # | Decision | Answer | Date | Why |
|---|---|---|---|---|
| 10 | Frontend/backend split | **B: Next.js as a BFF.** The browser holds only an HttpOnly, SameSite=Strict session cookie. The Next.js server holds/exchanges the JWT and calls FastAPI. The browser never sees the JWT. | 2026-11-25 | Limits damage from XSS (T-03). Fits `connect-src 'self'`, SameSite=Strict cookies and CSRF-protected POST approvals (§6.3). Cost: an extra hop and proxy code in Next.js. |

Follow-ups for this decision: Salma (frontend) and Mikhael (security) to confirm the session/JWT exchange design before the OpenAPI spec (contract 8) is frozen.
