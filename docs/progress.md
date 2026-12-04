# Progress log

Newest first. One line per meaningful change: date · who · module · control/threat IDs · what.

| Date | Who | Module | Controls / Threats | What |
|---|---|---|---|---|
| 2026-12-05 | Salma | frontend | C-01, C-04, C-05, C-07, C-15, C-16 | BFF session (HttpOnly cookie, CSRF), route/role allow-list proxy, mock backend; student chat with drop confirm, uploads, petitions; advisor queue (POST + CSRF); admin catalog two-admin approval, kill switch, audit viewer. VT-03 canary checked inert on a production build. |
| 2026-12-03 | Kareem | platform | C-03, R9 | `docker-compose.yml` with 4 networks + hardened containers (UID 10001, read-only FS, cap_drop ALL); verified: backend not on host, `net_app` has no route out, `dispatch_rw` can't write enrollments directly. CI (`.github/workflows/ci.yml`): unit, DB smoke, frontend build + npm audit, pip-audit, gitleaks; actions pinned by SHA. Makefile, `.env.example`. |
| 2026-12-03 | Kareem | supply chain | C-03, T-05, T-12, T-14 | Re-checked M1 pins against the registries: SF-01..SF-16 in `docs/remediation-log.md`. npm audit 4 -> 0, pip-audit 71 -> 0 (evidence in `docs/evidence/`). Model lock with per-file SHA-256. |
| 2026-12-03 | Kareem | contracts, db, frontend | C-01, C-02, C-04, C-05, C-06, C-11 | Phase 0 contracts as code (`backend/app/contracts/`, 41 unit tests). DB schema v0 + rule functions + RLS + audit hash chain (30 smoke checks). Next.js skeleton with per-request nonce CSP. Deviations DV-03..DV-06 pending team review. |
| 2026-12-03 | Kareem | docs | — | `plan.md`: roles, 7-day schedule, verification-test list. |
| 2026-11-25 | Kareem | docs | T-03 | Added `docs/decisions.md`; decision 10: Next.js as BFF (browser never holds the JWT). |
| 2026-11-25 | Kareem | repo | — | Repo created; `IMPLEMENTATION.md`, `.gitignore`, README and this log added. No implementation started. |
