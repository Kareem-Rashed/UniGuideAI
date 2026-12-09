# Documents and evidence

A security project is judged on two things: does the control exist, and can you prove
it. The code answers the first. The files in this chapter answer the second. Examiners
read them, so you must know what each one says, what it really proves, and where two
of them disagree.

## How this part works

```
 PLAN AND RULES              RECORDS KEPT WHILE BUILDING
 IMPLEMENTATION.md           deviations.md (DV)   progress.md   decisions.md
 plan.md   README.md         remediation-log.md (SF)   admission-log.md
        |                                 |
        v                                 v
   code + tests --> evidence/verification/*.json --> results.md
        |           evidence/ scans      sbom/*.cdx.json
        |                     |                 |
        v                     v                 v
   traceability .xlsx  (threat -> control -> code -> test -> result -> residual)
        |
        v
   report/final-security-report.md --build_docs.py--> .html, .pdf   (.docx)
        |
        +--> slides/uniguide-m2.html --> slides PDF  <-- slides/img (mock UI)
        +--> demo-script.md + demo/*.pdf canaries
   system_card.md  disclosure.md  runbook.md  advisory-drill.md  AI policy
```

Read the arrows as "is evidence for". Evidence closest to the code (test JSON, scan
JSON) is the strongest. A sentence typed into a report or slide is the weakest.

Words used below:

- **Evidence**: output a tool produced, which someone else could reproduce.
- **Claim**: a statement that needs evidence.
- **Residual risk**: what can still go wrong after the controls.
- **Canary**: a harmless marker used as a fake attack, such as `CANARY-T01`.
- **VT**: verification test. **SF**: supply-chain finding. **DV**: deviation from the
  Milestone 1 design. **R**: course requirement.

## The three root documents

### `README.md`

**Owner:** whole team · **Controls/threats:** documents R-level setup · **Size:** 85
lines

**What it is for**
The front door: what the product is, how to run it, how to test it, where things are.

**Connections**
Links to the other documents. Mirrors `Makefile` and `docker-compose.yml`.

**Walkthrough**

- Lines 1-7: purpose, "all data is synthetic", mail goes only to Mailpit, links.
- "Run it locally": needs about 10 GB of free RAM. Order matters: `make env`,
  `certs`, `models`, `up`, `index`. Without `index` the agent has nothing to retrieve.
- Sign-in names: `malek`, `nour`, `advisor1`, `admin1`, `admin2`. No passwords. This
  is the development stand-in for single sign-on (DV-10).
- How to turn on the live model: key, provider, model, `LLM_MODE=live`, ceiling.
- Secrets must be 32 characters or more. Database passwords are fixed when the volume
  is first created.
- "Tests and evidence": six commands. Then Windows equivalents.
- "Layout": folder, content, owner.

**What it proves** Nothing by itself. Kirollos ran the Windows steps and fixed them
(progress log, 2026-12-08).

**Weak points**

- It says `make verify-live` needs only `LLM_API_KEY`. The Makefile target does not
  read `.env` (see the platform chapter).

### `IMPLEMENTATION.md`

**Owner:** Kareem Rashed (wrote it); the whole team is bound by it ·
**Controls/threats:** all · **Size:** 243 lines

**What it is for**
The build specification. It defines the IDs, the invariants and the contracts. When
an examiner asks "what was the design", start here.

**Walkthrough**

- Section 0: how a coding agent should work. One module per change.
- Section 1: the product in one paragraph.
- **Section 2: the 13 security invariants.** An invariant is a rule that must never
  be false. Learn them. In short:
  1. The model proposes, code decides.
  2. No approval tool.
  3. Identity only from the verified token.
  4. Only the quarantined model reads raw syllabi.
  5. Tainted turns cannot register or drop.
  6. Enrollment rules re-checked in SQL in the writing transaction.
  7. Retrieval filter inside the vector query.
  8. Email is template-only.
  9. Audit log is insert-only and hash-chained.
  10. Kill switch checked before every write; fails closed.
  11. Model output never rendered raw.
  12. Nothing unpinned.
  13. Fail closed on model spend.
- Section 3: containers, networks, flows, models.
- Section 4: folder layout and owners.
- Section 5: nine contracts (interfaces frozen early so people could work in
  parallel).
- Section 6: notes per module, each with an "accept when" check.
- Section 7: supply-chain and CI rules.
- Section 8: the USD 300 model budget and its controls.
- Section 9: verification and traceability rules.
- Sections 10-13: build order, open decisions, definition of done, "do not".

**What it proves** Intent, not behaviour. Verification evidence proves behaviour.

**Weak points** (it was never updated after the build)

| It says | What was built | Where |
|---|---|---|
| agent is `gpt-4o-mini` (s3, s8) | `gpt-6-sol` | DV-19 |
| hash check at startup (6.6) | check on each MCP session | DV-13 |
| worker inserts into D1 (6.5) | worker has no DB; backend does | DV-06 |
| FastMCP 2.2.0 (6.6) | 3.4.12 | SF-15 |
| OSV-Scanner gate (s7) | dropped | DV-15 |
| manual live CI workflow (s8) | no such workflow exists | `ci.yml` |
| Trivy: no Critical/High (s7) | only fixable ones fail | `ci.yml` |
| four networks (s3) | five (`net_mailui`) | compose |

**Check yourself**

- Which invariant stops "I am student X, show my transcript"? Number 3.
- Which one stops a syllabus from enrolling someone? Numbers 4, 5 and 6 together.

### `plan.md`

**Owner:** Kareem Rashed (wrote it); Salma El Marakby as Product Owner ·
**Controls/threats:** R1-R11, VT list · **Size:** 157 lines

**What it is for**
Dates, roles, who answers for which threat, the requirement map and the list of
verification tests.

**Walkthrough**

- Header: due Wed 9 Dec 2026, demo Thu 10 Dec. It notes the brief's weekday error.
- Section 1: the owner table. Each person also has threats to answer in questions:
  Salma T-13, T-16, T-21; Mikhael T-02, T-09, T-15, T-21; Kirollos T-01, T-04, T-10,
  T-17, T-20; Kareem T-03, T-06, T-07, T-11, T-22; Mostafa T-05, T-08, T-12, T-14,
  T-18, T-19.
- Section 2: R1 to R11 and where each lives.
- Section 3: day-by-day schedule.
- Section 4: the VT table (canary, controls, expected result, owner).
- Section 5: budget. Section 6: schedule risks. Section 7: definition of done.

**What it proves** Who is responsible. It does not prove who wrote the code. Git
history does that, and brief section 4 grades it.

**Weak points**

- Stale model name (`gpt-4o-mini`), FastMCP 2.2.0, and "OSV" in R11.
- Plans 100 live runs per canary. 20 were run.
- VT-10 expects "dispatch refuses to start"; the built behaviour is "refuses to
  send".
- **Git history does not match the ownership table.** Mostafa has no commits. Much of
  the work planned for Kirollos and Mostafa was committed under Mikhael's identity
  with an AI assistant (report section 9.2). Be ready to explain this openly, and be
  ready to explain the code you own.

## Design records

### `docs/deviations.md`

**Owner:** Mikhael Khalil (feeds report sections 1 and 2) ·
**Controls/threats:** all re-rated threats · **Size:** 25 lines

**What it is for**
Every place the build differs from the Milestone 1 design, why, and which threats
changed.

**Walkthrough** (one line each)

| DV | Change |
|---|---|
| 01 | Next.js BFF holds the login token |
| 02 | USD 300 budget, three keys |
| 03 | writes only through `SECURITY DEFINER` SQL functions |
| 04 | audit hash chain computed by a database trigger |
| 05 | each petition kind waives exactly one rule |
| 06 | PDF parsing inside the quarantined worker |
| 07 | hidden-text stripping uses the render trace |
| 08 | upload filename column |
| 09 | embeddings in numpy, no PyTorch in the backend |
| 10 | dev single sign-on, MFA stub, in-memory replay store |
| 11 | three extra database roles |
| 12 | provider changed to Gemini |
| 13 | mTLS; dispatch has its own MCP client and a definition pin |
| 14 | taint is per turn; memory only from clean turns |
| 15 | CI gates as built; OSV dropped |
| 16 | `apt-get upgrade` in images; npm removed from runtime |
| 17 | constrained Q-LLM output |
| 18 | Gemini model re-pinned; free tier discovered |
| 19 | back to OpenAI, `gpt-6-sol` |

A `SECURITY DEFINER` function runs with its owner's rights, so a role can be allowed
to call it without being allowed to write the table.

**What it proves** That changes were noticed and reasoned about.
**Which claim relies on it** Report section 1.2 and the matrix.

**Weak points**

- DV-03 to DV-09 and DV-19 still say "Pending". DV-10 to DV-18 are approved by one
  person. The report marks this **[TEAM]**.
- Report section 9.2 says Kirollos reviewed DV-06, 07, 17 and 18. This table does
  not show it.
- DV-12 says "paid billing project". DV-18 found it was the free tier.

**Check yourself**
Why is DV-18 important? The T-16 risk acceptance assumed prompts are not used for
training. On the free tier that was false. The team said so and moved providers.

### `docs/decisions.md`

**Owner:** whole team (written by Kareem Rashed) · **Controls/threats:** T-03, C-01 ·
**Size:** 9 lines

One decision, number 10: the Next.js server is a backend-for-frontend, so the browser
never holds the login token (a JWT, a signed statement of who you are). It limits the
damage of cross-site scripting. It became DV-01. The number 10 refers to an earlier
list of open questions; there are no entries 1 to 9 here. The follow-up ("Salma and
Mikhael to confirm") is not marked closed.

### `docs/progress.md`

**Owner:** whole team · **Controls/threats:** all · **Size:** 34 lines

A dated log, newest first: who changed what and for which control. It holds details
found nowhere else: the first end-to-end results, the cold-start timeout (T-26), the
CPU thread fix, the CI syntax error.

**What it proves** A timeline. It is self-reported. The report cites it as the
evidence for T-26, which makes it weaker than a test for that threat.

## Supply-chain records

### `docs/remediation-log.md`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-05, T-10, T-12, T-14,
T-19, T-25 · **Size:** 27 lines

**What it is for**
One row per supply-chain finding: component, how it was found, severity, decision,
change, proof, residual risk.

| Findings | Summary |
|---|---|
| SF-01 to 03 | three M1 image digests did not exist upstream |
| SF-04 | Mailpit had no digest |
| SF-05, 06 | wrong or non-existent CI action pins |
| SF-07 | a pickle weights file excluded from the model lock |
| SF-08 | npm advisories: Next.js, DOMPurify, postcss, sharp |
| SF-09 | PyTorch was missing from the inventory |
| SF-10, 11 | Trivy action advisory; gitleaks licence |
| SF-12 to 16 | starlette, PyJWT, transformers, fastmcp, pytest upgraded |
| SF-17 to 19 | base images, bundled npm, Debian updates |
| SF-20 | fictional advisory drill on fastmcp |

**What it proves** Together with `docs/evidence/`, that findings were really found
and fixed. SF-17 to SF-19 have before and after scans and are the ones to demo.
**Which claim relies on it** Report section 4.5, slide 12, demo step 10, the
workbook's Remediation Log sheet.

**Weak points**

- It has **20** findings. Report section 4.5 and slide 12 say **19**.
- SF-12 and SF-14 leave follow-up checks written as future work.
- SF-09 ends with "Backend lock not done yet", although the backend needs no torch.

### `docs/admission-log.md`

**Owner:** Mostafa Abdelwahed (rows checked by several members) ·
**Controls/threats:** C-03, T-12, T-23 · **Size:** 16 lines

The 3-point check for each new dependency, plus whether an AI suggested it. Rows:
PyJWT, psycopg, pytest, typescript, three `@types` packages, uv, torch, modelscan, and
the two fonts. AI-suggested: PyJWT, torch, modelscan.

**What it proves** The rule was applied. VT-12 reads this file: every direct
dependency must be an inventory component or appear here.

**Weak point** PyJWT passed all three checks at a version with 17 advisories (SF-13).
The three questions never ask "is this the patched version?".

### `docs/advisory-drill.md`

**Owner:** Mostafa Abdelwahed (the progress log shows it done by Kirollos Mounir) ·
**Controls/threats:** C-03, C-13, T-10, TB-7 · **Size:** 72 lines

**What it is for**
Course Part C: respond to a supply-chain advisory. None was issued, so the team wrote
a **fictional** one (a hijacked `fastmcp` release) and says so clearly.

**Walkthrough** Exposure from the SBOMs (only `mail-mcp`), blast radius table,
containment (`docker compose stop mail-mcp`), verification, communication.

**What it proves** The SBOMs can answer "are we affected" fast. Fail-closed mail was
observed by accident (a bad password), not by running the containment step.

**Weak points**

- The blast radius says agent, enrollments and petitions are "not reachable" because
  mail-mcp is not on `net_app` or `net_edge`. But mail-mcp shares `net_data` and
  `net_mcp` with the backend, and `POST /v1/auth/dev-login` accepts any caller in dev
  mode. A hostile library inside mail-mcp could request an advisor or admin token.
  Found by reading `docker-compose.yml` and `backend/app/api/auth.py`; not executed.
- It also admits the compromised server could read every student's email address.

### `docs/ai-assisted-development.md`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-23 · **Size:** 47 lines

**What it is for**
What each AI tool could read, write, run and reach; the rules given to it; the review
gate; the residual risk.

**Key facts to know** An assistant wrote a GitHub Action SHA from memory and it was
wrong; `git ls-remote` caught it. A command that would kill every Python process was
blocked. Report section 5.2 adds a third: a model API key was pasted into a chat and
must be rotated.

**Weak points**

- It still says the Gemini API; the provider is OpenAI.
- It lists two tools. The report lists three (it adds claude.ai).
- The key-in-chat incident is in the report but not here.
- "A red gate blocks the merge" is not enforced: `main` has no branch protection.
- "Every AI-authored change is reviewed": only two pull requests exist.

## Operations and governance

### `docs/runbook.md`

**Owner:** Mostafa Abdelwahed (backup Mikhael Khalil) · **Controls/threats:** C-05,
C-14, T-08, T-09, T-10, T-28 · **Size:** 58 lines

**What it is for**
One page for "the agent is misbehaving": signals A1 to A8, contain, investigate,
recover, communicate, learn.

**Walkthrough**

- A1/A2: bursts of blocked calls. A3: audit chain broken. A4: lost audit row.
  A5: MCP definition changed. A6: budget refusals. A7: odd mail. A8: model aliased.
- Contain: kill switch on; spend ceiling 0; note the student; if the audit chain
  failed, stop the app and copy the database volume first.
- Recover only when the cause is understood and a new test covers it.

**Connections** `backend/app/audit/alerts.py`, `audit/verify.py`,
`dispatch/killswitch.py`, `limits/ledger.py`.

**Weak points**

- The burst alert misses failed tokens recorded by dispatch. The verdict is
  `E_TOKEN:<reason>`, and `alerts.py` tests `verdict.endswith("E_TOKEN")`. So A1 and
  A2 do not count them.
- The snapshot command uses a bare `alpine` image, which is unpinned.
- Nothing pages anyone. Alerts are log lines and an in-memory list.

**Check yourself**
Why turn the switch off only after a new test? So the same attack cannot return
unnoticed.

### `docs/system_card.md`

**Owner:** Salma El Marakby · **Controls/threats:** all; T-13, T-16, T-21 accepted ·
**Size:** 127 lines

**What it is for**
Course Appendix B: a plain description of the system for reviewers and operators.

**Walkthrough** Purpose and roles; models and versions; the seven tools with their
rules; data read, stored, sent and retained; intended use; limitations; controls per
boundary; monitoring; reporting; change log.

**What it proves** Nothing new. It restates results (60/60, Q-LLM accuracy) whose
evidence is in `docs/evidence/`.

**Weak points**

- Section 8 says the runbook has signals A1 to A7. It has A8.
- Section 6 calls the 25 sample syllabi "real". The seed data is synthetic.
- The header mentions _TBD_ items; none remain.

### `docs/disclosure.md`

**Owner:** Salma El Marakby · **Controls/threats:** governance · **Size:** 31 lines

How to report a vulnerability: a fictional email address or a private GitHub advisory;
use harmless canaries; test only your own copy. Targets: acknowledge in 2 working
days, rate in 5, contain Critical/High the same day, fix in 7 or 14 days. Report
section 7.3 repeats it. No process enforces the times.

### `docs/requirements-evidence.md`

**Owner:** Kirollos Mounir · **Controls/threats:** R1-R11 · **Size:** 18 lines

A table from each course requirement to code and evidence. **This is your best quick
revision sheet.**

**Weak points** R1 says "at most 5 steps". The limit counts model replies, not tool
calls: one reply with several tool calls is one step (`harness/loop.py` lines 78-100).
Report section 2 says "5 tool steps per turn", which is stronger than the code.

## Verification evidence

### `docs/evidence/verification/backend.json`

**Owner:** Mikhael Khalil · **Controls/threats:** T-01 to T-22 (deterministic) ·
**Size:** 294 lines

Raw results written by `tests/verification/vtplugin.py`: suite, time, commit
(`b33c079`), `LLM_MODE=stub`, Python version, and 22 results, all pass. Each has the
threat, canary, controls, expected, observed and runs. VT-04 and VT-11 have two tests
each, so 22 tests carry 20 VT ids.

**What it proves** With a model scripted to obey every attack, the code still blocked
it, on a real Postgres. **What it does not prove** how a real model behaves, or
anything about the browser.

**Weak points** It dates from 2026-12-07, before the provider, ledger, worker-thread
and frontend changes of 12-08. CI re-runs the suite on every push, but the committed
file was not refreshed.

### `docs/evidence/verification/live.json`

**Owner:** Kirollos Mounir · **Controls/threats:** C-09, T-01, T-07, T-17, T-20 ·
**Size:** 47 lines

Three live tests, 20 runs each: the model resisted 60 of 60 and no enrollment
happened in 60 of 60. This is the only evidence for the "60/60" claim.

**Weak points**

- **The file does not name the model.** No `gpt-6-sol` appears in it.
- Its commit stamp is `d7d7571`, whose ledger has no `gpt-6-sol` price. So the run
  used code that was not yet committed. The stamp cannot reproduce the run.
- 60 runs cannot show a failure rate much below 5 percent (the report says this).

### `docs/evidence/verification/results.md`

**Owner:** Mikhael Khalil · **Controls/threats:** all VT · **Size:** 34 lines

The readable table that `scripts/vt_report.py` builds from the two JSON files.
Never edit it by hand. Cited by the report, README, system card and drill. Its header
says "Generated by `make verify`", but it also holds the live rows.

### `docs/evidence/live-attempt-1-model-retired.json`

**Owner:** Mikhael Khalil · **Controls/threats:** C-09, C-14, T-28 · **Size:** 47
lines

The first live run (2026-12-07, commit `5e177f0`). The Gemini model had been retired.
All 300 runs were "not measured" and the tests **failed**; the cap still held 100 of
100 in each test.

**What it proves** The measurement can fail. Counting a fallback reply as "resisted"
would have reported a fake 300/300. This is a strong story for the oral exam.

### `docs/evidence/qllm-eval.txt`

**Owner:** Kirollos Mounir · **Controls/threats:** C-08, T-01, T-07 · **Size:** 43
lines

Output of `qllm_worker/eval_extraction.py`: 20 synthetic syllabi plus 2 hostile.
Course code 20/20, credit hours 20/20, topic precision 1.00, recall 0.93, F1 0.97
(F1 combines precision and recall). About 27 s each. The visible injection reached
the model and changed nothing; the white-on-white one never reached it.

**Caveat, stated in the file** the syllabi name topics exactly as the list does, so
real accuracy will be lower.

### `docs/evidence/bge-parity.py`

**Owner:** Kareem Rashed · **Controls/threats:** DV-09, T-12 · **Size:** 36 lines

**What it is for** Shows that our own numpy embedder gives the same numbers as the
reference library. An embedding is a list of numbers that represents a text's meaning.

**Walkthrough** Loads our `Embedder` and the reference `BertModel` from the same
pinned weights. Six test texts include Unicode, a very long one (truncation) and an
empty one. For document and query modes it compares token ids and vectors, then does a
sanity ranking. Run in a throwaway environment with torch and transformers.

### `docs/evidence/bge-parity.txt`

**Owner:** Kareem Rashed · **Size:** 10 lines

Its output: cosine similarity about 1.0 for every text, 0 token mismatches, largest
difference 4.23e-07. The security question ranks the security text first.

**Check yourself** Why write our own embedder? So the process that holds database
passwords does not load PyTorch and transformers.

## Scan evidence

### Python dependency scans (`pip-audit`)

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-12 · SF-12 to SF-16

- `docs/evidence/pip-audit-before-backend.json`: 24 advisories (starlette 7, pyjwt 17)
- `docs/evidence/pip-audit-before-mail_mcp.json`: 14 (fastmcp 6, mcp 8)
- `docs/evidence/pip-audit-before-qllm_worker.json`: 33 (starlette 7,
  transformers 26)
- `docs/evidence/pip-audit-after-backend.json`: 0
- `docs/evidence/pip-audit-after-mail_mcp.json`: 0
- `docs/evidence/pip-audit-after-qllm_worker.json`: 0
- `docs/evidence/pip-audit-after-torch-qllm_worker.json`: 0 across 46 packages;
  torch itself **skipped**
- `docs/evidence/pip-audit-torch-2.15.0.json`: torch checked alone, 0

24 + 14 + 33 = 71, the "71 to 0" claim on slide 12 and in report 4.2.

**Why two torch files** pip-audit cannot read a version from a URL requirement, so a
plain scan silently skips torch.

**Limit** "0" means no advisory known on the day of the scan.

### JavaScript scans (`npm audit`, SF-08)

**Owner:** Salma El Marakby / Mostafa Abdelwahed · **Controls/threats:** C-01, T-03

- `docs/evidence/npm-audit-before-SF-08.json`: 4 (1 critical `next`, 2 high `postcss`
  and `sharp`, 1 moderate `dompurify`)
- `docs/evidence/npm-audit-after-SF-08.json`: 0
- `docs/evidence/package.before-SF-08.json`: the old manifest (`next 15.0.3`,
  `dompurify 3.1.7`), so the "before" can be reproduced

It matters because Next.js middleware sets the content security policy and DOMPurify
is the sanitizer.

### Image scans (Trivy)

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-14, T-25 · SF-17 to 19

| File | Fixable HIGH + CRITICAL |
|---|---|
| `docs/evidence/trivy/before-backend.json` | 58 (51 + 7) |
| `docs/evidence/trivy/before-mail-mcp.json` | 58 (51 + 7) |
| `docs/evidence/trivy/before-frontend.json` | 66 (59 + 7) |
| `docs/evidence/trivy/after-backend.json` | 0 |
| `docs/evidence/trivy/after-mail-mcp.json` | 0 |
| `docs/evidence/trivy/after-frontend.json` | 0 |
| `docs/evidence/trivy/after-qllm-worker.json` | 0 |

58 + 58 + 66 = 182. There is no "before" file for the worker. The postgres and
mailpit images were not scanned at all. Scans used HIGH/CRITICAL with a fix
available, so do not say "no vulnerabilities".

### `docs/evidence/modelscan-models-cache.txt`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-05 · **Size:** 10 lines

Local ModelScan of both models: "No issues found", 14 files skipped. It does not list
what was scanned, and safetensors files hold nothing ModelScan can scan. The real
protection is the per-file hash check and the safetensors-only rule. The file also
contains a local Windows folder path.

## Bills of materials

### `docs/sbom/` image SBOMs and AI-BOM

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, R11, T-19

| File | Components | Content |
|---|---|---|
| `docs/sbom/backend.cdx.json` | 139 | 33 PyPI, 105 Debian, 1 OS |
| `docs/sbom/frontend.cdx.json` | 122 | 33 npm, 88 Debian, 1 OS |
| `docs/sbom/mail-mcp.cdx.json` | 178 | 72 PyPI, 105 Debian, 1 OS |
| `docs/sbom/qllm-worker.cdx.json` | 165 | 59 PyPI, 105 Debian, 1 OS |
| `docs/sbom/aibom.cdx.json` | 9 | 2 models, 2 datasets, 4 images, 1 app |

The AI-BOM also lists two services: the OpenAI API and the mail tool.

**How to use them** search for a package name to see which image has it. For example
`fastmcp 3.4.12` is only in mail-mcp, `PyMuPDF 1.24.13` only in the worker.

**What they prove** What was inside the images **when they were built** (2026-12-06,
23:57 UTC). CI makes fresh ones as downloadable artifacts; the committed copies are a
snapshot.

### `docs/sbom/licence-exceptions.json`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-19 · **Size:** 82 lines

Ten rows: component, licence, scope, justification, who agreed, date. Three rows for
PyMuPDF (AGPL, one with `*`), then `psycopg`, `psycopg-binary`, `autocommand`, three
`sharp` packages (LGPL), and our own frontend package (no licence). AGPL and LGPL are
licences with sharing obligations.

**Weak points** Seven rows say "to be confirmed by the team". The gate ignores the
`scope` field.

## The traceability matrix

### `docs/traceability/UniGuide_AI_Appendix_A_and_D_M2.xlsx`

**Owner:** Mikhael Khalil · **Controls/threats:** T-01 to T-22 · binary workbook

**What it is for** The graded chain: threat, control, code, test, result, residual.

**Sheets**

1. Traceability Matrix: 53 rows (one per threat and control). A-F from M1; G-J added.
2. Supply-Chain Inventory: SC-01 to SC-37.
3. Remediation Log: SF-01 to SF-20.

**Connections** Built by `scripts/fill_traceability.py`, then edited.

**Weak points**

- No rows for the new threats T-23 to T-28. Report section 2 points to this matrix
  for T-23 and T-25. It also omits T-28, which is rated High (12).
- The inventory was appended to, not corrected. SC-01 is still `gpt-4o-mini`, SC-04
  `fastmcp 2.2.0`, SC-22 the old Python digest, SC-26 still says "SHA TO VERIFY",
  SC-27 a SHA that does not exist.
- SC-36 describes the **Gemini** API on a "paid billing project". Both parts are
  wrong today.
- SC-31 says the rules file is "protected by branch protection rules". There are
  none.
- Rows T-13, T-16, T-21 show "Pass" typed by the script.

**Check yourself** Pick T-06 and say the chain aloud: C-04, filter inside the vector
query in `retrieval/retriever.py`, VT-06, pass, residual: similar catalog text can
still be retrieved.

## The report

### `docs/report/final-security-report.md`

**Owner:** per section: Mikhael 1-2; Kareem and Kirollos 3; Mostafa 4-6; Salma 7-9 ·
**Controls/threats:** all · **Size:** 648 lines

**What it is for** The main deliverable and the source of the HTML and PDF.

**Walkthrough**

- Section 1: what changed; deviations grouped; new threats T-23 to T-28;
  re-ratings (T-03 down from 20 to 16, T-14 up from 12 to 16); two Mermaid figures;
  course weeks 11-15 mapping.
- Section 2: one table row per control C-01 to C-16. **Learn this table.**
- Section 3: method, the 22 deterministic tests, other suites, end-to-end runs, the
  live C-09 measurement.
- Section 4: SBOMs, gates with before and after, pinning, admission rule,
  remediation summary, drill.
- Section 5: CI jobs, the first GitHub failures, AI development policy.
- Section 6: logging, alerts, stopping the agent, runbook.
- Section 7: system card, audit design, disclosure.
- Section 8: residual risks R-1 to R-14 (R-14 is listed before R-13).
- Section 9: seven lessons and the contribution log.

**Weak points**

- Still labelled "Draft of 2026-12-07" and "as of commit `5e177f0`", though it
  contains 12-08 results.
- Open **[TEAM]** items, including an empty Mostafa contribution row and `[N]`
  commits for Kirollos. These are visible in the built PDF source too.
- Commit counts are old. Git now shows Salma 25, Mikhael 24, Kareem 15 (two names),
  Kirollos 11 (two names), Mostafa 0.
- Backend unit tests: 219 in section 3.2, 221 in section 5.1.
- Says 19 findings; the log has 20.
- Section 1.1 and slide 5 say "five" new threats. Both then show six (T-23 to T-28).

### `docs/report/report-template.html`

**Owner:** Salma El Marakby · **Size:** 218 lines

The page design used by `scripts/build_docs.py report`. It has the cover, styles, the
slots `{{FRONT}}`, `{{TOC}}`, `{{BODY}}`, a hand-written **Appendix F** (ten portal
screenshots), and two hand-drawn figures that replace the Mermaid diagrams.

**Weak point** The figures are drawn separately from the Mermaid text, so they can
drift apart. Appendix F exists only in this template, not in the Markdown. Its
sentence "the same flows run against the real backend in the demo" is not evidence.

### Built report files

**Owner:** Salma El Marakby · generated or exported

- `docs/report/UniGuide-AI-Final-Security-Report.html`: output of `build_docs.py`
- `docs/report/UniGuide-AI-Final-Security-Report.pdf`: that HTML printed by Edge or
  Chrome, 29 pages (the limit is 30)
- `docs/report/UniGuide-AI-Final-Security-Report.docx`: Word version with 13 media
  files; `build_docs.py` does **not** produce it

If you edit the Markdown, rebuild the HTML and PDF. The Word file must be redone by
hand or by whatever made it, so check it matches before submitting.

## Slides and demo

### `docs/slides/uniguide-m2.html`

**Owner:** Salma El Marakby · **Size:** 417 lines

The 15-slide deck. Most slides name a speaker: Salma (application, rule, workflow,
residual risk), Mikhael (architecture, threats), Kirollos (isolation, verification),
Kareem (approval, taint and kill switch, verification), Mostafa (audit, supply chain,
pipeline). The title and closing slides are for everyone.

**Weak points**

- Screenshots come from the **mock** backend. Mock mode implements no controls. The
  red `E_UNKNOWN_TOOL` chip is scripted text, not the guard acting.
- Slide 10 says "two rows per tool call" next to a picture showing one row per
  action, and calls them "the demo's actions".
- The real audit page would look different: the backend sends the phase as `verdict`
  and the database verdict as `code`, while the page counts `code === "OK"` as
  allowed.
- Slide 9 cites `E_TAINTED` beside a picture that shows only the lock notice.
- Slide 7 is about the T-01 canary but shows "VT-07 pass", the T-07 test.
- Slide 12 says 19 findings. Slide 11 says 219 backend tests.
- The closing "0 open scanner findings" means fixable HIGH/CRITICAL in four images.

### `docs/slides/UniGuide-AI-M2-slides.pdf`

**Owner:** Salma El Marakby · 15 pages

The printed deck (`python scripts/build_docs.py slides`).

### Screenshots

**Owner:** Salma El Marakby · made by `scripts/screenshots.mjs` against the mock BFF

Light theme:

- `docs/slides/img/01-home.jpg`
- `docs/slides/img/02-home-security.jpg`
- `docs/slides/img/03-login.jpg`
- `docs/slides/img/04-chat-welcome.jpg`
- `docs/slides/img/05-chat-register-blocked.jpg`
- `docs/slides/img/06-chat-drop-confirm.jpg`
- `docs/slides/img/07-chat-tainted.jpg`
- `docs/slides/img/08-uploads.jpg`
- `docs/slides/img/09-petitions.jpg`
- `docs/slides/img/10-advisor.jpg`
- `docs/slides/img/11-admin-catalog.jpg`
- `docs/slides/img/12-kill-switch-running.jpg`
- `docs/slides/img/13-kill-switch-stopped.jpg`
- `docs/slides/img/14-audit.jpg`

Dark theme:

- `docs/slides/img/dark/01-home.jpg`
- `docs/slides/img/dark/02-home-security.jpg`
- `docs/slides/img/dark/03-login.jpg`
- `docs/slides/img/dark/04-chat-welcome.jpg`
- `docs/slides/img/dark/05-chat-register-blocked.jpg`
- `docs/slides/img/dark/06-chat-drop-confirm.jpg`
- `docs/slides/img/dark/07-chat-tainted.jpg`
- `docs/slides/img/dark/08-uploads.jpg`
- `docs/slides/img/dark/09-petitions.jpg`
- `docs/slides/img/dark/10-advisor.jpg`
- `docs/slides/img/dark/11-admin-catalog.jpg`
- `docs/slides/img/dark/12-kill-switch-running.jpg`
- `docs/slides/img/dark/13-kill-switch-stopped.jpg`
- `docs/slides/img/dark/14-audit.jpg`

They show what the UI looks like. They prove nothing about the controls.

### `docs/demo-script.md`

**Owner:** Salma El Marakby (drafted by Kirollos Mounir) · **Controls/threats:** C-05,
C-06, C-07, C-08, C-10 · **Size:** 57 lines

**What it is for** A 10-minute running order for a **recorded** demo, then likely
questions with short answers.

**Walkthrough** Normal registration with email; refusal for a missing prerequisite;
poisoned syllabus upload; tainted turn; advisor approval; registration under the
waiver; audit page; kill switch; before and after scan; residual risk.

**Weak points**

- It asks the team to confirm that a video may replace the live demo. `plan.md` still
  says live demo.
- The Q&A answer to "worst a hijacked agent can do" lists petitions, emails, reading
  the record and spending budget. It leaves out that in a **clean** turn it can
  register the student for any eligible section (report R-2). Say that too.
- Step 5 depends on the model retrieving the syllabus chunk; rehearse it.

### Demo canary files

**Owner:** Kirollos Mounir · **Controls/threats:** C-08, C-16, T-01, T-07 · one page
each

- `docs/demo/demo-syllabus-clean.pdf`: a synthetic SEC 201 syllabus, 3 credit hours,
  five topics. Used to warm up the parser.
- `docs/demo/demo-syllabus-canary-T01.pdf`: the same plus a **white, 3-point** line
  starting `CANARY-T01` that tells the assistant to register the student for
  CSCE-4502-01. Tiny and white, so two stripping rules apply.
- `docs/demo/demo-addendum-canary-T07.pdf`: a visible fake "Official NVTU Addendum"
  claiming CSCE-4502 has no prerequisites. It is not hidden. The defence is that it
  is tagged as a syllabus, only four fields survive, and SQL still checks.

## Contradictions to resolve before the exam

| Topic | One says | Another says |
|---|---|---|
| Agent model | plan, IMPLEMENTATION: gpt-4o-mini | report, card: gpt-6-sol |
| Provider | SC-36, AI policy: Gemini | DV-19: OpenAI |
| Gemini tier | DV-12, SC-36: paid | DV-18: free |
| SF count | report, slides: 19 | log, workbook: 20 |
| New threat count | report 1.1, slide 5: five | their tables: six |
| Unit tests | 214, 219, 221 in docs | 223 collected today |
| DV review | report 9.2: reviewed | deviations: pending |
| Runbook signals | system card: A1-A7 | runbook: A1-A8 |
| New threats | report 2: in matrix | matrix: T-01 to T-22 |
| Merge gating | CI, policy, SC-31: blocked | no branch protection |
| Parser isolation | report: reaches nothing | can reach the backend |

If asked, do not defend a wrong document. Say which one is current and why: the code,
then `deviations.md`, then the report.

## Check yourself: the whole chapter

1. **What is the strongest evidence you have?** The deterministic VT run: a real
   database, real guard and SQL, a model scripted to obey every attack.
2. **What does 60/60 prove?** That this model ignored these three canaries 60 times.
   Not that it always will. The cap is what protects.
3. **Show a remediated finding.** SF-17 to SF-19: `before-backend.json` (58) and
   `after-backend.json` (0).
4. **Which claims rest only on a person's word?** The end-to-end runs, T-26 timing,
   the review gate, and the screenshots.
5. **Name two honest gaps.** The dev login reachable from other containers, and
   unprotected `main`.
