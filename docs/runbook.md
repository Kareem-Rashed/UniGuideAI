# Incident runbook: misbehaving agent (Report §6, brief §5.3)

One page. For the on-call engineer (Mostafa; backup: Mikhael). Commands assume the compose stack.

## 1. Signals (what pages you)

| ID | Signal | Where | Meaning |
|---|---|---|---|
| A1 | `uniguide.alert` `burst_user`: ≥ 5 blocked calls by one student in 60 s | `docker compose logs backend \| grep burst_` and the admin audit page (Alerts) | Something in that student's context (syllabus, petition note, message) keeps pushing the agent toward forbidden tools |
| A2 | `burst_global`: ≥ 20 blocked calls across students in 60 s | same | Campaign, poisoned shared content (catalog/index) or a guard regression |
| A3 | `python -m app.audit verify` exits 1 | on demand (start of every shift, and before turning the kill switch off) | D5 edited or deleted outside the app: treat as a security incident, not a bug |
| A4 | `result audit row lost` (CRITICAL) or proposal rows with no matching result | backend log | Audit DB unavailable while tools run, or a crash mid-call |
| A5 | `mail-mcp tool definition does not match the frozen pin` (CRITICAL) | backend log | mail-mcp or FastMCP changed (T-10); mail is already failing closed |
| A6 | `E_BUDGET` from every turn; ledger near `LLM_SPEND_CEILING_USD` | chat replies, `llm_usage` | Runaway use or a loop (T-08); calls are already being refused |
| A7 | Unexpected mail in Mailpit (http://127.0.0.1:8025) | Mailpit | Template/recipient bug; the sink is local, nothing leaves |
| A8 | `provider served model X for pinned Y` (WARNING, `uniguide.llm`) | backend log | The provider aliased the pinned model ID to another model (DV-18). Deterministic controls are unaffected; re-run `make verify-live` before trusting the C-09 fraction, then pin the new ID through a reviewed PR |

## 2. Contain (first 5 minutes)

1. **Stop the agent's side effects:** admin portal → Kill switch → **On** (or `POST /v1/admin/kill-switch {"on": true}` as an MFA admin).
   Dispatch refuses every DB write and MCP call from the next call on (`E_KILL_SWITCH`); reads keep working.
   The toggle itself writes an `admin` audit row. If the backend or DB is unhealthy the switch already counts as ON (fail closed).
2. If the model provider is involved (A6, odd outputs): set `LLM_SPEND_CEILING_USD=0` and `docker compose up -d backend`.
   Every model call is now refused before it leaves the host.
3. If one student is the source (A1): note the `user_id` and `agent_session` from the alert. Don't delete anything.
4. If D5 integrity failed (A3): stop the stack (`docker compose stop backend frontend`) and snapshot the DB volume
   (`docker run --rm -v uniguideai_pgdata:/d -v $PWD:/o alpine tar czf /o/pgdata-<date>.tgz /d`) before touching anything.

## 3. Investigate

- `docker compose exec backend python -m app.audit verify`: chain intact? First bad row id?
- Admin audit page or `app.audit.verify.recent()`: filter by the student/session. Each call has a `proposal` row (guard verdict,
  arguments, capability id) and a `result` row (code). Arguments are untrusted text: read them, never paste them into a shell or browser.
- Which content tainted the turn? Syllabus chunks: `SELECT chunk_id, ref_id FROM app.chunks WHERE owner_student_id = '<id>'`
  (as the DB owner). Petition notes: `app.petitions`.
- Did anything change state? `enrollments`, `petitions`, `catalog_change_requests`, Mailpit. Compare with the `result` rows.
- Spend: `SELECT bucket, sum(cost_usd) FROM app.llm_usage GROUP BY 1`.

## 4. Eradicate and recover

- Hostile upload: mark the upload failed and delete its D3 chunks (`DELETE FROM app.chunks WHERE ref_id = '<syllabus_id>' AND source = 'syllabus'`), then `make index`.
- Wrong enrollment/drop (should be impossible past C-06; if it happened, it's a Critical bug): fix the row through the registrar
  (DB owner), record it, open a bug with the audit row ids.
- Changed MCP definition (A5): pin mail-mcp back to the locked version, rebuild, confirm the startup check passes. Only update
  `FROZEN_DEFINITION_SHA256` through a reviewed PR after reading the new definition.
- Leaked or committed key: rotate it at the provider, update `.env`, restart, and record it in the final report (brief §3.1).
- Turn the kill switch **Off** only after the cause is understood and a verification test (`make verify`) covers it.

## 5. Communicate

- Students affected: plain message through the registrar: what happened to *their* record, what was undone.
- Team + instructors: incident note within 24 h (timeline, audit row ids, root cause, new test). Blameless.
- Reporter (if external): acknowledge per `docs/disclosure.md`.

## 6. After

Add a canary for the attack path to `tests/verification/`, re-run `make verify`, update the threat model (new or re-rated threat) and
the remediation log if a dependency was involved.
