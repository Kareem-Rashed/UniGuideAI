# Deviations from the Milestone 1 design

Record every divergence from M1 here **before** it merges: what changed, why, and which threats were re-rated. These feed Report §1 (threat-model revision) and §2 (control implementation).

| ID | Date | What changed | Why | Threats re-rated | Approved by |
|---|---|---|---|---|---|
| DV-01 | 2026-11-25 | Next.js is a BFF: the browser holds only an HttpOnly SameSite=Strict session cookie; the JWT stays server-side (decision 10). | Limits XSS token theft; fits `connect-src 'self'`. | T-03 likelihood unchanged (still injection-reachable), impact of a successful XSS reduced: no bearer token to steal. Re-rate in M2. | Team |
| DV-02 | 2026-12-03 | LLM budget is the $300 credit with three keys (dev/verify/demo) instead of $25/month provider cap and $50/month course budget. | Course provided credit. | T-08 controls unchanged; C-14 and asset A-5 wording updated. | Team |
| DV-03 | 2026-12-03 | Enrollment, drop and petition writes go through `SECURITY DEFINER` SQL functions (`app_register`, `app_drop`, `app_submit_petition`). `dispatch_rw` has **no** direct INSERT/UPDATE/DELETE on enrollments, sections or petitions. | Makes C-06 structural as well as deterministic: the only write path runs the rule checks. | T-01, T-04, T-17, T-20 residual lowered (no bypass via a dispatch bug). | Pending team review |
| DV-04 | 2026-12-03 | D5 hash chain is computed by a database trigger, not by the application writer. | Any writer (dispatch, CMS, advisor) gets the same chain; the app cannot forget or forge `prev_hash`. | T-09 residual lowered. | Pending Mostafa review |
| DV-05 | 2026-12-03 | Petition kind decides which rule an approved petition waives: `prereq_waiver` skips the prerequisite check, `overload` the 18-credit cap, `closed_section` the seat check. Holds are never waived. | M1 said "unless D6 holds an approved petition" without saying which rule; one approval must not waive everything. | T-01, T-04 residual lowered. | Pending team review |
