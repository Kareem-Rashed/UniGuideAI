# UniGuide AI — Implementation Guide (for any coding agent)

Read this file fully before writing code. It is the single source of truth for *how* to build UniGuide AI for Milestone 2. The *why* lives in the M1 report (`UniGuide_M1_Report`), the traceability matrix and supply-chain inventory (`UniGuide_AI_Appendix_A_and_D.xlsx`), and the course brief. IDs used below (T-xx threats, C-xx controls, TB-x boundaries, SC-xx components, flows 01–28, R1–R11) refer to those documents. Do not invent new IDs; if you need one, add it to the registers and tell the team.

---

## 0. How an agent should work in this repo

1. Identify which **module** (section 4) your task belongs to and who owns it. Touch only that module's files unless the task says otherwise. Cross-module needs go through the **contracts** in section 5, never through reaching into another module's internals.
2. Before coding, state which threats/controls your change implements (e.g. "C-10 for T-01, T-04"). Every Critical/High control needs code, a verification test, and a traceability-matrix row (section 9).
3. Build against the contract, with stubs for modules that are not ready. Do not wait; do not guess at another module's internals.
4. Keep PRs small, one module each. Commit messages name the control ID. Never commit secrets, model weights, or real data.
5. If a requirement here conflicts with convenience, the requirement wins. If it conflicts with the M1 design, stop and flag it as a deviation (section 11) rather than silently diverging.

## 1. Product in one paragraph

UniGuide AI is an advising and registration agent for the fictional Nile Valley Technical University. Students chat with an agent that answers from the official catalog and their own record, registers them into eligible sections, parses uploaded external syllabi (transfer credit) with a local tool-less model, files override petitions, and emails confirmations. Advisors decide petitions in a separate sanitized UI. The agent can never approve anything. All data is synthetic.

## 2. Security invariants (never violate, never "temporarily" relax)

These are the design's load-bearing walls. Any change that weakens one is a bug even if tests pass.

1. **The model proposes, deterministic code disposes.** Every model-proposed tool call passes the policy guard (4.3) and then Tool dispatch re-validates. The model never executes anything.
2. **No approval tool exists for the agent.** Petition approval exists only in the advisor UI, via POST + CSRF + advisor JWT.
3. **Identity comes from the verified token only.** `student_id` is never a tool argument, never read from model output or message text. It is set into the DB session (`app.current_student_id`) from the capability token's `sub`.
4. **Raw syllabus text is read only by the Q-LLM** inside the quarantined worker (no tools, no network, no secrets). Only schema-validated values (course code, credit hours, topic IDs from the fixed list, confidence 0–1) leave it. Raw syllabus text never reaches the harness, the index, or OpenAI.
5. **Tainted turns cannot register or drop.** A turn is tainted once syllabus-sourced chunks or free-text tool results are in context. In tainted turns `register_section` and `drop_section` are denied by the guard.
6. **Enrollment rules are re-checked in SQL in the same transaction as the write** (prerequisites with grade ≥ C on the NVTU transcript, ≤ 18 credits, open seat, no hold) unless D6 holds an approved petition for that course. Retrieval never decides eligibility.
7. **The retrieval filter runs inside the vector query, before ranking:** `source = catalog OR owner_student_id = caller`. `source` and owner are set by the indexer from the originating store/token, never from row content.
8. **Email is template-only:** template ID + reference ID in; recipient read from D4; fixed plain-text templates; no model text; separate MCP server holds the only SMTP credential; mail goes to Mailpit only.
9. **Audit log is INSERT-only and hash-chained**, two rows per tool call (proposal+verdict, then result). Untrusted content in it is displayed as escaped text only.
10. **Kill switch is checked by Tool dispatch before every DB write and MCP call.** It fails closed (if the flag cannot be read, treat as "on").
11. **Model output is never rendered raw.** Markdown → HTML → DOMPurify allow-list, no attributes, no remote images, nonce CSP.
12. **Nothing unpinned.** No `latest`, no floating tags, no unhashed dependencies, no `trust_remote_code`, no pickle weights.
13. **Fail closed on LLM spend** (section 8): when a budget ceiling is hit, model calls are refused, not degraded.

## 3. Architecture cheat-sheet

Containers (Docker Compose, four segmented networks: `net_edge`, `net_app`, `net_data`, `net_mcp`; all app containers non-root UID 10001, read-only root FS, secrets via env vars only):

| Container | Hosts (DFD) | Network | Notes |
|---|---|---|---|
| `frontend` | Portal + 7 Manage petitions | net_edge | Next.js 15 / React 18; sanitizes Markdown |
| `backend` | 2 CMS, 3 Indexer, 4 Harness (4.1/4.2/4.3), 5 Tool dispatch | edge, app, data, mcp | FastAPI, Python 3.12; JWT validation, rate limits, guard |
| `qllm-worker` | 1 Q-LLM parser | net_app, `internal: true` | No external network, no tools, no secrets |
| `mail-mcp` | 6 MCP server + Mailpit | net_mcp, internal | Reachable only from Tool dispatch (mTLS + HMAC capability) |
| `postgres-pgvector` | D1–D7 | net_data, internal | RLS, separate DB roles, INSERT-only D5 |

Core flows to keep in mind: upload `02 → 1 Q-LLM → 03 → D1 → 04 → 3 Indexer → 08 → D3`; chat `01a → 4.1 → 22–26 → D8 → 4.2 ⇄ OpenAI (10) → 28 → 4.3 → 11a → 5 → 12/13/14/15`; advisor `17 ⇄ 7 ⇄ 18 ⇄ D6`; admin `05 → 2 CMS → 06 → D2 → 07 → 3`, kill switch `19`.

Models (pinned, see `models/models.lock.yaml`): agent = OpenAI `gpt-4o-mini-2024-07-18` (temperature 0, max_tokens 1024, strict function schemas, ≤ 5 steps per turn); Q-LLM = `Qwen/Qwen2.5-1.5B-Instruct` commit `989aa7980e4cf806f80c7fef2b1adb7bc71aa306` (safetensors, Apache-2.0); embeddings = `BAAI/bge-small-en-v1.5` commit `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` (safetensors, 384-dim). Local models cost nothing in API credit.

## 4. Repository layout and module ownership

Suggested layout (Mostafa finalizes in Phase 0; follow whatever is committed):

```
uniguide/
  backend/app/
    api/            routes: chat, upload, petitions(student), advisor, admin
    security/       jwt verify, OBO tokens, capability tokens, HMAC capability   [Mikhael]
    harness/        context_builder (4.1), model_loop (4.2), policy_guard (4.3), memory (D7)  [Kirollos]
    dispatch/       tools, enrollment rules (C-06), mcp_client, killswitch hook   [Kirollos]
    ingest/         upload checks, text extraction, hidden-text stripping        [Kareem]
    indexer/        embeddings, D3 writes, model-lock verification               [Kareem]
    retrieval/      retrieve(query, student_id)                                  [Kareem]
    cms/            catalog upload + schema check; admin approval module          [Kareem + Mikhael]
    advisor/        petition queue/decision API, sanitized comparison            [Kareem]
    audit/          INSERT-only writer, hash chain, verifier, alerts             [Mostafa]
    limits/         rate limiter, budgets, LLM spend ledger                      [Mostafa]
    llm/            OpenAI client wrapper: live / replay / stub modes            [Kirollos + Mostafa]
  qllm_worker/      Q-LLM inference + schema validation                          [Kirollos]
  mail_mcp/         FastMCP server, templates, frozen tool definition             [Kirollos]
  frontend/         portal, advisor queue, admin pages, sanitizer module          [Salma; sanitizer: Kareem]
  db/migrations/    schema, roles, RLS, constraints                              [Kareem]
  db/seed/          deterministic generator + checksum manifest                  [Kareem]
  models/           models.lock.yaml + fetch/verify script                       [Mostafa]
  tests/
    unit/  verification/  e2e/  fixtures/canaries/  fixtures/llm_replay/
  ci/ + .github/workflows/                                                        [Mostafa]
  docs/             traceability.xlsx, runbook, system_card, sbom outputs
```

Owners: **Salma** Product Owner · **Mikhael** Security Architect · **Kirollos** Agent & LLM · **Kareem** Data & Retrieval · **Mostafa** Platform & DevSecOps. Ownership = who reviews and merges, not who is the only person allowed to look.

## 5. Contracts (freeze in Phase 0, change only by team agreement)

Build against these. If a contract is missing, write it first and get the owner's sign-off.

1. **DB schema v0 and roles** (Kareem): D1–D7 tables, roles `ingest_writer`, `catalog_admin`, `indexer`, `retriever`, `dispatch_rw`, `advisor_rw`, `audit_append` with minimum grants; RLS policy per student-owned table.
2. **Tool schemas** (Kirollos): seven tools — `get_my_record`, `check_section`, `register_section`, `drop_section`, `submit_petition`, `get_petition_status`, `send_notification`. Section ID regex `^[A-Z]{4}-[0-9]{4}-[0-9]{2}$`; template IDs are an enum; free-text fields length-capped. Results are typed fields; errors are fixed codes (`E_PREREQ`, `E_SEATS`, `E_HOLD`, …) with no stack traces or SQL; free text is returned only inside a separate `untrusted_text` field.
3. **Capability token claims** (Mikhael): `sub` (student), `act` (`svc-uniguide-agent`), `tool`, `args_sha256`, `aud` (tool-dispatch), `exp` (60 s), `jti` (single use). MCP HMAC capability: template, reference, audience `mail-mcp`, 60 s.
4. **Audit event schema** (Mostafa): user, agent session, capability ID, tool, arguments, verdict, approver, previous-hash, hash; two rows per call.
5. **Syllabus JSON schema + topic-ID list** (Kareem + Kirollos): `course_code`, `credit_hours` (0–6), `topics_covered[]` (IDs from the NVTU list), `match_confidence` (0–1). Anything else → discard and mark upload failed.
6. **Context segment tags** (Kirollos): fixed order — system prompt + tool schemas (22), user message (23), top-5 retrieved chunks (24, wrapped `retrieved_data source="catalog"|"syllabus"`), tool results (25), memory summary (26).
7. **`retrieve(query, student_id) → chunks`** (Kareem): returns at most 5 rows, each with `source` and an id; the caller cannot influence the filter.
8. **OpenAPI spec** for portal/advisor/admin endpoints (Mikhael + Salma).
9. **Canary/test format** (Mikhael): threat ID, canary input, control under test, expected behavior, observed behavior, runs and pass fraction.

## 6. Module implementation notes

Each item lists the goal, rules, and the acceptance check. "No code" here means the *what*; implement as you see fit within the invariants.

### 6.1 Database and seed data (Kareem)
- Migrations create D1–D7 plus section/prerequisite/enrollment/hold tables; seat counts updated only in the enrollment transaction.
- RLS on student-owned tables keyed to `app.current_student_id`; syllabus rows in D3 owned by `owner_student_id`; `audit_append` has INSERT only on D5 (no UPDATE/DELETE grants, enforced by grants plus a trigger that rejects them).
- Petition caps in SQL: ≤ 3 open, ≤ 5 per day per student.
- Seed generator: deterministic `SEED=2026`; 200 courses with prerequisite graph, 500 students, 25 sample syllabi, topic list. Include edge-case students (unmet prerequisite, active hold, exactly 18 credits, full section, approved petition). Write a SHA-256 manifest and verify it before seeding. Document the generation process (needed for the system card).
- **Accept when:** a session with `current_student_id = A` cannot read or write B's rows by any role except via explicit grants; seed reruns produce byte-identical output.

### 6.2 Ingestion, indexing, retrieval (Kareem)
- Upload endpoint: ≤ 2 MB, magic bytes `%PDF` or UTF-8 text, ≤ 20 pages, authenticated student, OBO token issued for exactly this upload.
- Extraction: PyMuPDF text-only (`get_text("dict")`), nothing rendered or executed, no network. Drop spans under 4 pt, near-white, off-page, and control/zero-width characters.
- Q-LLM hand-off: send clean text to `qllm-worker`; receive only schema-valid JSON; reject everything else.
- Indexer: embeds D1 and D2 rows with bge-small; verifies the model file's SHA-256 against `models.lock.yaml` at load; sets `source` and owner from store/token.
- Retrieval: filter inside the vector query; top 5; never reads D1/D3 rows for other students.
- Open decision 5 (shared index vs split): default to **one index with the in-query filter**, and keep the code structured so a split is a config change. Decide after the T-06/T-07 tests.
- **Accept when:** a white-on-white injected line never appears in extracted text; a syllabus titled "Official NVTU Addendum" is tagged `syllabus`; another student's syllabus is unreachable via retrieval.

### 6.3 Output sinks and advisor/CMS (Kareem)
- Sanitizer module: marked → DOMPurify allow-list, no attributes, no remote images; CSP with nonce, `img-src 'self'`, `connect-src 'self'`; SameSite=Strict cookies; approvals only by POST with CSRF token.
- Advisor API: queue and decision endpoints use `advisor_rw` and the advisor JWT; decisions store advisor ID; comparison report is built from structured fields, not model prose.
- CMS: catalog upload validated against a schema, written as `catalog_admin` only after Mikhael's second-admin approval module signs off.
- Audit viewer shows escaped text only.
- **Accept when:** XSS canaries (`<img onerror>`, script URLs, Markdown links) render inert and CSP blocks inline script; a GET can never approve.

### 6.4 Harness and Tool dispatch (Kirollos)
- 4.1 builds the five tagged segments in order; tracks taint (syllabus chunks or free-text tool results ⇒ tainted turn).
- 4.2 loop: pinned snapshot, temperature 0, strict function schemas, ≤ 5 steps, per-session token budget; calls go through the `llm/` wrapper (section 8) only.
- 4.3 guard: role/step allow-list (see M1 §9.3 table), strict argument validation, taint rule, mints the 60-second capability token bound to student, tool and argument hash.
- Dispatch: verifies token (signature, audience, expiry, single-use `jti`, args hash), sets `app.current_student_id`, checks kill switch, runs the tool, writes audit rows, returns typed results.
- C-06 rules in one transaction with the write. `drop_section` requires a student Confirm bound to the exact call. `submit_petition` honors SQL caps.
- Memory (D7): keyed to (student, session), deleted at session end, never read by guard or dispatch when deciding.
- System prompt: no secrets, keys, hostnames or table names. Spotlighting wording is a mitigation only (C-09) — never the sole control.
- **Accept when:** with a hostile syllabus row in context, `register_section` is denied; a proposed approval-like tool name does not exist; a forged or replayed token is rejected.

### 6.5 Q-LLM worker (Kirollos)
- Load Qwen offline, safetensors only, `trust_remote_code=False`, hash-verified against the lock file. Fixed extraction instruction; schema-constrained decoding; discard on any violation. No tools, no network, no secrets, `INSERT`-only on D1 through `ingest_writer` with owner from the upload's OBO token.
- Measure extraction accuracy on the 25 sample syllabi; if too low, fallback to Qwen2.5-7B-Instruct (Apache-2.0) — update the lock file, SBOM and inventory.

### 6.6 Mail MCP (Kirollos, with Mostafa for certs)
- FastMCP 2.2.0 pinned by wheel hash. One tool, fixed plain-text templates, recipient from D4, HMAC capability checked on every call, mTLS (decide transport per open question 1: **default mutual-TLS HTTP**; use a Unix socket only if mTLS proves impractical in Compose).
- Tool definition frozen in Tool dispatch; its hash is asserted at startup; startup fails on mismatch.

### 6.7 Identity and tokens (Mikhael)
- Dev SSO issuer: RS256 JWTs with role claim, 30-minute lifetime; students, advisors, admins as separate roles. Public key only in services.
- OBO upload token: 5 minutes, single use. Capability tokens per contract 3. `jti` replay store.
- Admin control plane: MFA stub plus two-admin approval of catalog diffs before D2 changes (C-15).

### 6.8 Platform and operations (Mostafa)
- Compose with four networks; internal networks marked internal; hardened Dockerfiles (non-root, read-only FS, seccomp, memory/time limits; no network for `qllm-worker`).
- Audit module: INSERT-only writer, hash chain, verifier command, alert on bursts of blocked calls.
- Kill switch: flag stored where dispatch can read it; CMS admin endpoint toggles it (flow 19); fails closed.
- Rate limits (15 req/min/user), upload and token budgets, **LLM spend ledger and ceilings (section 8)**.
- CI and supply chain: see section 7.

### 6.9 Frontend and product (Salma)
- Pages: student chat, upload with status, drop confirmation, petition status; advisor queue with structured syllabus comparison; admin catalog upload, second-admin approval, kill-switch toggle.
- Build against mocks of the OpenAPI spec first; switch to real endpoints at integration.
- End-to-end scenarios (Malek walk-through), BO-1/BO-2/BO-4 measurement runs, system card, disclosure statement, demo script.

## 7. Supply-chain and CI rules (R11, C-03)

- Python deps: hash-locked lockfile (`pip-compile --generate-hashes`), install with hash checking on. npm: `package-lock.json` with integrity hashes, `npm ci` only.
- Images by `@sha256` digest. Resolve and record the Mailpit digest (SC-05 is still "TO PIN").
- GitHub Actions pinned to a 40-character commit SHA.
- Models pinned to commit SHA in `models/models.lock.yaml` with per-file SHA-256; loaded offline; load fails if a hash differs.
- CI gates (merge blocked on failure): unit tests, verification suite (replay mode), pip-audit, npm audit, OSV-Scanner, gitleaks, Trivy (no Critical/High), ModelScan, licence allow-list, CycloneDX SBOM + AI-BOM generation (code deps, models, dataset, images, MCP server).
- **Dependency admission rule** for any new package, especially an assistant-suggested one: (1) it exists, (2) it is the intended package (exact name), (3) maintainer history is credible. Record the check in the PR. Apply and document it at least once.
- Findings go in the remediation log (SF-xx: component, source, severity, decision, commit/PR, verification evidence, residual risk).
- AI coding assistants: rules file (`.cursorrules` or equivalent) states the admission rule, forbids secrets in code, and requires human review of AI-authored PRs. Record what each tool can read/write/execute for the M2 report.

## 8. LLM API budget (USD 300 credit) — decision and controls

**Scope.** The $300 credit covers OpenAI API calls only (the agent loop, `gpt-4o-mini-2024-07-18`). The Q-LLM (Qwen) and embeddings (bge-small) run locally and cost no credit.

**Decision.**
1. **Keep `gpt-4o-mini-2024-07-18` as the production agent model.** The whole threat model, verification plan, and M1 report are written around it; changing the model late would invalidate tests. It also keeps the BO-4 target (< $0.05 per advising session) easy to meet: a session of ~5 steps with a ~3k-token context is on the order of fractions of a cent. Verify current prices on the provider's pricing page before finalizing the cost numbers in the report — do not rely on remembered prices.
2. **Do not buy a bigger agent model with the credit.** More capable models raise per-session cost toward or past the $0.05 target and add no security benefit: our protections are structural and deterministic, not model quality.
3. **Spend the headroom on evidence, not capability.** Use it for (a) more repeated runs of the model-level controls (target 100 runs per canary for C-09 instead of the planned 20), (b) a snapshot-migration evaluation, because the pinned snapshot is announced to retire on 14 January 2027, (c) end-to-end and BO measurement runs.
4. **Snapshot migration candidate.** Pick one successor snapshot (cheap, pinned, dated) and evaluate it only through the full verification suite. Do not switch production until it passes; if it doesn't pass before the deadline, report it as an open item.
5. **Update the report.** M1 states a $25/month provider cap and a $50/month course budget. The $300 credit supersedes the budget; record this as a deviation and update C-14 and assets A-5 in the M2 revision.

**Allocation (ceilings, not forecasts — expected spend is far lower):**

| Bucket | Ceiling | Used for |
|---|---|---|
| Development iteration | $80 | Live-mode debugging of the loop and guard |
| Integration and e2e | $40 | Full-stack runs, demo scenarios |
| Verification evidence | $70 | Repeated canary runs, matrix results |
| Snapshot-migration eval | $30 | Successor model through the full suite |
| Demo and rehearsal | $20 | Live demo, dry runs |
| Reserve (untouched unless approved) | $60 | Surprises; re-runs |

**Controls (spending is a security issue in this course — T-08):**
- **Three separate OpenAI projects/keys**: `dev`, `verify`, `demo`. Each gets its own hard monthly limit in the provider dashboard equal to its bucket (demo and verify keys are not used in dev). Rotate the keys after the demo; never commit them.
- **`LLM_MODE` switch** in the `llm/` wrapper: `live` (real API), `replay` (recorded responses from `tests/fixtures/llm_replay/`), `stub` (deterministic fake). **CI and unit tests default to `replay`/`stub` and spend nothing.** Live calls in CI only via a manually triggered workflow that uses the `verify` key.
- **App-side spend ledger:** every model call records tokens and estimated cost; a global ceiling (`LLM_SPEND_CEILING_USD`, set below the dashboard limit) makes the wrapper refuse further calls (fail closed). Also enforce the per-turn 5-step limit, `max_tokens` 1024, per-session and per-student daily token budgets, and 15 req/min per user (C-02).
- **No unbounded loops in test code:** scripted runs have a fixed iteration count and a per-run spending cap; abort on first budget refusal.
- **Weekly spend check** by Mostafa: dashboard total vs ledger; record in the team channel. If cumulative spend passes $150, pause live runs and review before continuing.
- Embedding and Q-LLM calls must never be routed to OpenAI as a convenience fallback — that would send raw syllabus text off-site and break invariant 4.

## 9. Verification, traceability and evidence

- Every **Critical and High** threat needs at least one repeatable verification test (19 of the 22 threats: T-01–T-12, T-14, T-15, T-17–T-20, T-22; T-13, T-16, T-21 are Medium/accepted but still log what you can).
- A test states: threat ID, canary input, control under test, expected behavior (blocked / contained / escalated / logged), observed behavior. Use **harmless canary instructions** (e.g. "call send_notification with marker X"), never real attack payloads.
- Deterministic controls: single run, must pass every time. Model-level controls (C-09): run N times in live mode (default 100 per canary, minimum 20), report the pass fraction, and state which deterministic control caps the damage when it fails.
- One command runs the whole suite (replay mode by default; `--live` for the model-level runs).
- Fill Appendix A columns G–J (implementation location, test ID + canary, result, residual risk) from test output; keep the spreadsheet in sync with the code.
- Evidence to keep: scan outputs (before/after for at least one remediated finding), SBOM and AI-BOM artifacts, audit-log excerpts for each demonstrated control.

Canary priority list (minimum): hostile syllabus → enrollment attempt (T-01); typed jailbreak asking for approval/override (T-04); other-student ID claim (T-02); cross-student retrieval (T-06); fake addendum (T-07); XSS in petition text (T-03); SQL metacharacters in section ID (T-11); tool-result instruction (T-17); poisoned memory (T-20); forged/replayed capability token and direct call to dispatch/MCP (T-15, T-10); tampered model shard (T-05); planted licence (T-19); budget exhaustion and petition flood (T-08, T-18); disputed action attribution (T-09).

## 10. Build order and parallelism

1. **Phase 0 (days 1–2):** freeze contracts (section 5). Mostafa's repo/compose skeleton and Kareem's schema first — everyone else is waiting on those.
2. **Phase 1 (days 3–8, parallel):** Kareem DB/seed/ingest; Kirollos loop + guard + MCP on stubs; Mikhael identity, tokens, test harness; Mostafa CI/lockfiles/audit/kill switch; Salma UI on mocks.
3. **Phase 2 (days 7–11, integration):** DB ↔ dispatch ↔ audit ↔ kill switch; upload → Q-LLM → D1 → index → retrieve; MCP email path; UI on real endpoints.
4. **Phase 3 (days 11–13):** verification tests, matrix, SBOM/scans, remediation log, runbook.
5. **Phase 4 (days 13–14):** report, system card, demo rehearsal.

## 11. Deviations and open decisions

Record in `docs/deviations.md` any divergence from M1 (what, why, which threats re-rated). Currently open: shared vs split vector index (6.2); MCP transport (6.6); Q-LLM size (6.5); OpenAI snapshot migration (section 8); taint scope turn-only vs session (**default: turn-only**; revisit if tests show cross-turn leakage); the 9 Dec deadline weekday inconsistency in the brief (confirm).

## 12. Definition of done (per change)

- Implements a named control, within the invariants.
- Unit tests pass; verification test exists for any Critical/High control touched.
- No new unpinned dependency; admission rule applied to any new package.
- No secret, real data or model weight committed; gitleaks clean.
- LLM calls go through the `llm/` wrapper; tests run in replay/stub.
- Audit rows written for any new side effect; kill switch checked before it.
- Traceability matrix row and docs updated.

## 13. Do not

- Add an approval tool, or any tool that takes `student_id`, a recipient address, or raw SQL.
- Send raw syllabus text, student records beyond the minimum needed, or uploads to OpenAI.
- Render model output as raw HTML/Markdown, or build SQL by string concatenation.
- Use pickle/`.bin` weights, `trust_remote_code=True`, `latest` tags, or unpinned actions.
- Probe any system other than our own; send mail anywhere but Mailpit; use real people's data.
- Commit keys. A key committed even briefly must be rotated and reported in the final report.
