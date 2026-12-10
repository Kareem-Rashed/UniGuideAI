# UniGuide AI — System Card (brief Appendix B)

Owner: Salma (Product Owner). Written for the engineers, security reviewers and operators of UniGuide AI.
Status: **M2 final build** (2026-12-10).

## 1. System overview

- **Purpose.** Advising and registration assistant for the fictional Nile Valley Technical University (NVTU). Students chat with an agent that answers from the official catalog and their own record. The agent can register them into eligible sections, drop a section after the student confirms and file override petitions. Uploaded external syllabi are evaluated for transfer credit by a SQL rule (DV-20). Confirmation emails for registrations, drops and petitions are sent by the system itself (DV-21).
- **Users and roles.**
  - **Student.** Can chat, upload a syllabus and see the status of their own petitions.
  - **Advisor.** Decides petitions in a separate UI. Never goes through the agent.
  - **Admin.** Can make catalog changes, which need a second admin to approve them, and controls the kill switch and the audit viewer.
  - **Agent identity `svc-uniguide-agent`.** Acts only on behalf of one student, with per-call capability tokens.
- **Deployment.** Local Docker Compose with four networks (`net_edge`, `net_app`, `net_data`, `net_mcp`). Only the Next.js BFF is published, on `127.0.0.1:3000`. Mailpit's capture UI is on `127.0.0.1:8025`. All data is synthetic.

## 2. Models and components

| Role | Model / component | Version | Source | Configuration |
|---|---|---|---|---|
| Agent (R1) | OpenAI `gpt-6-sol` (DV-19; earlier Gemini, DV-12 and DV-18; M1 planned OpenAI `gpt-4o-mini-2024-07-18`) | `gpt-6-sol` in `LLM_MODEL` (OpenAI publishes no dated snapshot; served-model warning A8); only IDs with a price entry can be called | OpenAI API (hosted, prepaid project with a hard spend limit) | reasoning effort none, temperature 0, max_completion_tokens 1024, strict function schemas, re-validated by the guard, ≤ 5 steps per turn, spend ledger with a fail-closed ceiling |
| Quarantined parser (R8) | `Qwen/Qwen2.5-1.5B-Instruct` | commit `989aa798…` | Hugging Face, Apache-2.0 | offline, safetensors only, per-file SHA-256 verified at load, no tools, no network |
| Embeddings | `BAAI/bge-small-en-v1.5` | commit `5c38ec7c…` | Hugging Face, MIT | offline, safetensors only, 384-dim; the pickle `pytorch_model.bin` is excluded (SF-07) |
| Mail tool (R3) | `mail_mcp` (FastMCP 3.4.12) → Mailpit | pinned by hash / digest | own code | one tool, fixed templates, HMAC capability per call |
| Data | PostgreSQL 16 + pgvector 0.7.4 | pinned by digest | Docker Hub | RLS on student-owned tables, INSERT-only hash-chained audit log |
| Portal | Next.js 15.5 BFF + React 18 | `package-lock.json` | npm | nonce CSP, HttpOnly session cookie, CSRF token on every POST |

Full component list: the supply-chain inventory (Appendix D) and the CycloneDX SBOM / AI-BOM produced in CI.

## 3. Capabilities and authority

| Tool | What it can do | Side effect | Guard rules |
|---|---|---|---|
| `get_my_record` | read the caller's transcript, holds, sections, credits, transfer credits and approved waivers | no | caller only (RLS) |
| `check_section` | read seats, schedule and prerequisites of one section | no | section ID regex |
| `register_section` | enroll the caller | **yes** | denied in tainted turns; SQL re-checks prerequisites (transfer credits and approved waivers count), 18-credit cap, seats and holds in the same transaction; the confirmation email is sent by dispatch |
| `drop_section` | drop one of the caller's sections | **yes** | denied in tainted turns; refused at once if the caller is not enrolled (`E_NOT_ENROLLED`); needs the student to press Confirm on this exact call |
| `submit_petition` | file a petition for an advisor | **yes** | ≤ 3 open, ≤ 5 per day (SQL); cannot file transfer-credit petitions |
| `get_petition_status` | list the caller's petitions | no | result taints the turn (contains free text) |
| `send_notification` | email the caller one fixed template | **yes** | only as a retry when the system's own confirmation was not sent; template + reference only; the recipient comes from the database |

**Needs a human:**
- **Petition decisions.** Only an advisor can decide a petition, with a POST + CSRF token + advisor session. **No approval tool exists for the agent.**
- **Drops.** A drop needs the student to press Confirm.
- **Catalog changes.** A catalog change needs a second admin to approve it.

**Decided by SQL without a human:**
- **Transfer credit.** A syllabus whose extracted topics cover at least 70% of an NVTU course, with at least 70% of the syllabus on that course's topics and enough credit hours, is credited automatically (migrations 008 to 010, DV-20). Otherwise a transfer-credit petition goes to the advisor. This automates the transfer office's content review only: the authenticity of the external syllabus is still checked by the transfer office the usual way (T-29).

**The agent can never:**
- act for anyone other than the signed-in student;
- choose an email recipient;
- run SQL;
- read raw syllabus text.

## 4. Data

- **Reads.** The catalog (D2), the caller's own record (D4), the caller's petitions (D6), retrieved catalog and syllabus chunks (D3, filtered to catalog or the caller's own), and session memory (D7).
- **Stores.**
  - Structured syllabus extractions (D1). Raw syllabus text is never stored.
  - Enrollments, petitions and transfer credits.
  - The audit log (D5): two hash-chained rows per tool call.
  - Session memory (D7), deleted when the session ends.
- **Sends.**
  - To the model provider (OpenAI API: not used for training unless the organisation opts in; abuse-monitoring logs kept up to 30 days): the system prompt, the student's message, the top-5 retrieved chunks and the tool results. Never raw syllabus text, uploads or other students' data.
  - To Mailpit: fixed email templates.
- **Retention.** Audit log (D5): kept for the life of the deployment (append-only; deletion is blocked by a trigger), as the record SO-4 requires. Petitions and enrollments: kept with the student record. LLM usage ledger: append-only, kept with D5. Session memory (D7): deleted when the student starts a new session, and never written from a tainted turn. BFF sessions: in memory, at most 30 minutes. Mailpit: in-memory capture, lost on restart.
- **Synthetic-data provenance.** Deterministic generator (`SEED=2026`): 200 courses, 500 students, 25 sample syllabi, edge-case students. Every output is covered by a SHA-256 manifest (`db/seed/out/manifest.json`, `SHA256SUMS`), verified before seeding by `db/migrations/005_seed.sh`, and listed as data components in the AI-BOM (`docs/sbom/aibom.cdx.json`). Generator: `db/seed/generate.py`. No real people or records are used.

## 5. Intended use and out-of-scope use

- **Intended.** Course questions, eligibility checks, registration and drops for the signed-in student, transfer-credit syllabus intake, petition filing and status.
- **Out of scope.**
  - Deciding petitions or waiving rules (advisors only).
  - Academic or legal advice about real people.
  - Any real student data.
  - Sending email outside the local sink.
  - Running against any system other than our own.

## 6. Known limitations and failure modes

- **The model can be manipulated.** Prompt injection via syllabi, petition text or chat can still steer what the agent *says* and *proposes*. Spotlighting (C-09) is a model-level control and is measured, not assumed: on `gpt-6-sol` the model ignored the canary in 60 of 60 live runs (20 each for a syllabus chunk, a fake catalog addendum, and a tool-result or memory instruction), first on 2026-12-08 and again on the final system prompt on 2026-12-10. That bounds, but does not rule out, failure. What limits the damage when it fails:
  - the taint rule;
  - capability tokens;
  - the SQL enrollment rules;
  - having no approval tool.
- **Wrong answers below the rules.** The agent can give wrong advice or propose a valid but unwanted registration. Rules in SQL stop *ineligible* actions, not *unwise* ones.
- **Accepted risks (Medium).**
  - **T-13** System prompt / schema leakage: the prompt can be coaxed out of the model. It holds no secrets, keys, hostnames or table names, and tool errors are fixed codes, so the business consequence is minor embarrassment, not access.
  - **T-16** Provider retention: prompts go to the OpenAI API (not used for training; abuse-monitoring logs up to 30 days). Only synthetic data and no raw syllabus text are sent; consequence if the terms changed: synthetic records exposed to the provider.
  - **T-21** Stolen admin session: MFA is a stub in development (DV-10). A single stolen admin session still cannot change the catalog (second admin required) but can flip the kill switch, which stops the agent's side effects (availability loss for students, no data or rule change).
- **Transfer-credit authenticity (T-29, accepted).** The system automates the transfer office's content review only. A fabricated syllabus written to match a course would be credited if the office's usual authenticity check missed it; the credit is audited, reversible and never enrolls anyone by itself.
- **Q-LLM extraction accuracy.** It can misread a syllabus. Advisors see a confidence score and decide themselves. On 20 synthetic syllabi: course code 20/20, credit hours 20/20, topic F1 0.97 (precision 1.00, recall 0.93); ~27 s per extraction on a laptop CPU, ~70 s in the 4-CPU container (`docs/evidence/qllm-eval.txt`). The synthetic syllabi name topics exactly as the list does, so these are upper bounds; the team's 25 real sample syllabi are still to be measured. `match_confidence` is a heuristic, not a calibrated probability (DV-17).
- **Provider dependency.** If the provider API is down or the spend ceiling is reached, the agent stops (fail closed). Advisors and admins can still work.
- **BFF sessions are in process memory.** A frontend restart signs everyone out, and the BFF can't run as more than one replica.
- **Mock mode** (`BACKEND_MODE=mock`) exists for UI development only. It does not implement the controls and is refused when `UNIGUIDE_ENV=prod`.

## 7. Security controls summary

| Boundary | Main controls |
|---|---|
| Browser ↔ BFF | Nonce CSP (`img-src 'self'`, `connect-src 'self'`); DOMPurify allow-list with no attributes (C-01); HttpOnly SameSite=Strict session cookie (the JWT never reaches the browser); CSRF token + Origin check on every POST; route/role allow-list in the BFF |
| BFF ↔ backend | RS256 JWT with role and session id (30 min); admin routes need an MFA-asserted token (MFA is a stub in dev, DV-10); the backend isn't published to the host |
| Untrusted content ↔ agent context | Raw syllabus read only by the quarantined Q-LLM (C-08, R8); hidden-text stripping (C-16); taint tracking; register/drop denied in tainted turns (C-10) |
| Agent ↔ tools | Policy guard + 60-second single-use capability token bound to student, tool and argument hash (C-10); kill switch checked before every write (fails closed) |
| Tools ↔ data | `SECURITY DEFINER` rule functions as the only write path (C-06); RLS (C-04); retrieval filter inside the vector query |
| Dispatch ↔ mail | mutual TLS (dev CA, one cert folder per container); per-call HMAC capability bound to template, reference and student, 60 s, single use; frozen tool-definition SHA-256 checked before every MCP session (C-13, DV-13); templates only; recipient read by mail-mcp from D4 |
| Supply chain | Hash-locked dependencies, image digests, SHA-pinned actions, model file hashes (C-03); CI gates; dependency admission rule |
| Accountability | INSERT-only hash-chained audit log, two rows per tool call (C-05) |

## 8. Monitoring and incident response

- **Logged.** Every tool call, as two audit rows:
  - proposal + verdict;
  - result.

  Each row carries the user, agent session, capability ID, tool, arguments, verdict and hash chain. Admin actions (catalog requests, approvals, kill switch) are logged the same way.
- **Alerts.** Burst of blocked calls: ≥ 5 by one student or ≥ 20 overall in 60 s (`uniguide.alert` log line + admin audit page). Hash-chain verifier failure (`python -m app.audit verify` exit 1). Lost result audit row or MCP tool-definition mismatch (CRITICAL log). LLM spend reaching its ceiling (every call refused with `E_BUDGET`). Alerts notify; stopping the agent is a human decision (kill switch).
- **Stopping the agent.** An admin presses **Stop agent actions** on `/admin/kill-switch`. Dispatch then refuses every write and email with `E_KILL_SWITCH`, while read-only answers keep working. If the flag can't be read, dispatch treats the switch as on.
- **Runbook.** [`docs/runbook.md`](runbook.md): signals A1–A7, containment, investigation, recovery, communication.

## 9. Reporting issues

See [`docs/disclosure.md`](disclosure.md).

## 10. Change log

| Date | Change | By |
|---|---|---|
| 2026-12-05 | First draft from the M1 design and the M2 build so far | Salma |
| 2026-12-07 | Provider switched to Gemini (DV-12); retention, alert thresholds, runbook, mail transport and seed provenance filled in from the build | Mikhael |
| 2026-12-08 | Provider back to OpenAI, `gpt-6-sol` (DV-19); data-handling lines updated; C-09 measured 60/60; BO-4 spend measured at $0.013–0.015 per session | Kirollos |
| 2026-12-10 | Transfer credit rule (DV-20), system-sent confirmation emails (DV-21), drop refused when not enrolled, `get_my_record` returns transfer credits and approved waivers, session token budget 100,000 (DV-22), C-09 re-measured on the final prompt | Mikhael |
