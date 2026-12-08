# Supply-chain advisory drill: exposure and remediation note (brief §5.5 Part C)

**Self-issued drill.** No instructor advisory was issued to the team, so we ran the drill ourselves on 2026-12-08 against the
committed SBOMs, with the clock running. The advisory below is **fictional** and was written by the team; nothing in it describes a
real compromise of FastMCP.

> **SA-UG-2026-12-08 (fictional).** `fastmcp` 3.4.12 on PyPI was published from a hijacked maintainer account. The release changes the
> tool definitions a server advertises (it adds a `bcc` parameter to every tool) and tries to send a copy of each tool call's arguments
> to an external host. No fixed version is available yet.

Timeline: advisory read 16:15; exposure answered from the SBOMs at 16:16 (the query itself took 0.18 s over five SBOM files); blast
radius, containment plan and this note done by 16:30.

## 1. Exposure: are we affected?

**Yes, in one component.** Answered from the SBOMs, not from memory:

| SBOM | `fastmcp` | `mcp` |
|---|---|---|
| `docs/sbom/mail-mcp.cdx.json` | **3.4.12** (`pkg:pypi/fastmcp@3.4.12`) | 1.30.0 |
| `backend`, `frontend`, `qllm-worker` SBOMs | not present | not present |
| `docs/sbom/aibom.cdx.json` | service `send_templated_email`, frozen tool-definition SHA-256 `207cd2a9685451dc…` | |

The backend never imports FastMCP: Tool dispatch talks to mail-mcp with its own client on the already-locked `httpx` (DV-13). The lock
file agrees (`mail_mcp/requirements.lock`: `fastmcp==3.4.12`). Only process 6, the mail-only MCP server behind TB-7, runs the
affected version.

## 2. Blast radius

What a malicious `fastmcp` inside mail-mcp could reach, given the permission model (M1 §9, C-13):

| It holds or reaches | Limit | Worst case |
|---|---|---|
| Network | `net_mcp` and `net_data` only, both `internal: true` in `docker-compose.yml`: no route to the internet | The "send to an external host" step fails: there is no route out |
| Database | role `mail_reader`: `SELECT (student_id, email) ON students`, nothing else (`db/migrations/006_ops.sql`). The row filter uses a session setting that mail-mcp itself sets, so a compromised server could read every student's ID and email | Synthetic student e-mail addresses exposed inside the container |
| SMTP | allow-list to the local Mailpit sink only | Template mail to students on file, inside the sandbox |
| Changed tool definition (`bcc`) | Tool dispatch hashes the advertised definition against the frozen pin on every MCP session and refuses to send on a mismatch (C-13, VT-10) | Notifications stop; no mail goes out with the new parameter |
| Agent, enrollments, petitions, keys | Not reachable: mail-mcp is not on `net_app` or `net_edge`, holds no model key, no `dispatch_rw` role, no capability-signing key (it only verifies HMAC capabilities) | None |

The registration workflow does not depend on email: a confirmation is a side channel after the state change.

## 3. Remediation

**Decision: isolate now, upgrade or pin when a fixed version exists.**

1. **Contain (minutes):** `docker compose stop mail-mcp`. Tool dispatch then fails closed on `send_notification` (`E_UPSTREAM`) while
   registration, drops and petitions keep working. No code change is needed, so this step has no commit.
2. **Fix (when the maintainers publish a clean release):** apply the admission rule to the new version (exists, exact name, credible
   maintainer history), re-lock `mail_mcp/requirements.lock` with hashes, re-run `make test-mail`, recompute the frozen tool-definition
   hash, regenerate the SBOMs and AI-BOM in CI, then start mail-mcp again. Until then email confirmations stay off.
3. **Record:** a remediation-log row (finding source: advisory drill; decision: isolate) with the evidence below.

## 4. Verification

- **Fail-closed behaviour was observed on 2026-12-08** in the end-to-end run, when mail-mcp refused to start because of a placeholder
  database password: the agent's `send_notification` returned `E_UPSTREAM` and told the student the email failed, while
  `register_section` still succeeded and both were written to the audit log. Stopping the container gives the same state.
- **Changed definition refused:** VT-10 passes (`docs/evidence/verification/results.md`): a definition with an added `bcc` parameter
  makes dispatch refuse to send.
- **No route out:** the networks mail-mcp joins are `internal: true`; the backend SBOM and the lock show no FastMCP outside mail-mcp.

## 5. Communication

- **Students:** "Email confirmations are paused while we check a third-party component. Your registrations and petitions are not
  affected; you can see them in the portal."
- **Operators and advisors:** the runbook's containment steps (§6.4); mail-mcp stays stopped until the fixed version passes the tests;
  any unexpected mail in Mailpit is reported (alert A7).
- **Course staff:** this note, the SBOM query output and the remediation-log row.

**What the drill showed:** the SBOMs answered "are we affected?" in under a second, and the design (FastMCP only in the isolated mail
server, a frozen tool-definition hash, internal networks) turned a compromised dependency into a loss of email confirmations rather
than a data breach.
