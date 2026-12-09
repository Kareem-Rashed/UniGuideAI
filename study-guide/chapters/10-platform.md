# Platform, CI and supply chain

This chapter covers the files that decide how UniGuide AI is built, started, checked
and shipped. Most are owned by Mostafa Abdelwahed. If they are wrong, good
application code can still run in an unsafe way.

## How this part works

Four ideas run through all of these files.

1. **Segmentation.** Each part runs in its own container. A container is an isolated
   process with its own filesystem. Containers can only talk if they share a network.
2. **Least privilege.** Each container and database role gets only what it needs.
3. **Pinning.** Everything we download is named by an exact version and a hash. A hash
   (SHA-256 here) is a fingerprint of bytes. If one byte changes, the hash changes.
4. **Gates.** CI (continuous integration) is a server that runs checks on every push.
   A failed check is meant to stop the change.

```
 developer laptop                                GitHub Actions (ci.yml)
 ----------------                                -----------------------
 .env.example --make env--> .env                 push to main / pull request
 dev_certs.sh -----------> certs/                   |
 model_lock.py ----------> models/cache/            +- unit, worker, mail tests
        |                                           +- pins   (check_pins.py)
        v                                           +- verify (vt_report.py)
 docker-compose.yml  (make up)                      +- images (Trivy + SBOM)
        |                                           |    +- aibom.py
        v                                           |    +- check_licenses.py
  net_edge   frontend --- backend                   +- modelscan, db-smoke
  net_app               backend --- qllm-worker     +- pip-audit, npm audit
  net_data   postgres --- backend --- mail-mcp      +- gitleaks
  net_mcp    backend --- mail-mcp --- mailpit
  net_mailui                          mailpit --> 127.0.0.1:8025

 results: docs/evidence/verification/*.json --vt_report.py--> results.md
          results.md + code layout --fill_traceability.py--> traceability .xlsx
```

Words used below:

- **SBOM**: software bill of materials, a list of every component in a build.
- **AI-BOM**: the same list for things scanners miss, such as models and datasets.
- **CycloneDX**: the JSON format both are written in.
- **mTLS**: mutual TLS. Both sides of a connection show a certificate.
- **HMAC**: a keyed fingerprint. Only holders of the key can make or check it.

## The running stack

### `docker-compose.yml`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, C-08, C-13, TB-4, TB-7,
T-14, T-22 · **Size:** 162 lines

**What it is for**
It describes the six containers, their networks, limits and secrets. Without it there
is no isolation between the PDF parser, the database and the mail server. It is what
makes several trust boundaries real.

**Connections**
Called by: `make up`, `make index`, `docs/runbook.md`. Calls: the four Dockerfiles.
Reads: `.env`, `models/cache/`, `certs/`, `db/migrations/`, `db/seed/out/`.
Also read by `scripts/aibom.py` (image list), `scripts/check_pins.py` (digests) and
verification test VT-22 (worker isolation).

**Walkthrough**

`x-hardened` (lines 5-12) is a reusable block. `&hardened` names it and `<<: *hardened`
copies it into a service.

```yaml
x-hardened: &hardened
  read_only: true
  user: "10001:10001"
  cap_drop: [ALL]
  security_opt: ["no-new-privileges:true"]
  tmpfs: ["/tmp:size=64m,mode=1777"]
  pids_limit: 256
  restart: unless-stopped
```

| Key | What it does | Attack it limits |
|---|---|---|
| `read_only` | root filesystem cannot be written | planting a backdoor file |
| `user` | runs as UID 10001, not root | root bugs, host escape |
| `cap_drop: [ALL]` | removes all Linux root powers | raw sockets, mounts |
| `no-new-privileges` | setuid programs gain nothing | privilege escalation |
| `tmpfs` | a 64 MB in-memory `/tmp` | filling the disk |
| `pids_limit` | at most 256 processes | fork bombs |
| `restart` | restarts after a crash | (availability only) |

The comment on line 9 notes that Docker's default seccomp profile stays on. Seccomp is
a kernel filter on which system calls a process may make.

`networks` (lines 14-19):

- `net_edge`: browser to frontend to backend. Not internal.
- `net_app`: backend to Q-LLM worker. `internal: true` means no route out.
- `net_data`: backend and mail-mcp to Postgres. Internal.
- `net_mcp`: backend (tool dispatch) to mail-mcp to Mailpit. Internal.
- `net_mailui`: only so Mailpit's web page can be published. Not internal.

IMPLEMENTATION.md says "four networks". There are five. The fifth is for the demo UI.

`volumes` (lines 21-22): `pgdata` keeps the database between restarts. Migrations run
only when this volume is empty. So changing a password in `.env` later does nothing
until `docker compose down -v` deletes the volume.

`frontend` (lines 25-37):

- `<<: *hardened`: the block above.
- `build: ./frontend`: build from `frontend/Dockerfile`.
- `networks: [net_edge]`: it can reach only the backend. It cannot reach Postgres.
- `ports: ["127.0.0.1:3000:3000"]`: published on loopback only. Other machines on the
  Wi-Fi cannot connect. Removing `127.0.0.1:` would expose the portal to the network.
- `BACKEND_URL`: where the BFF forwards calls. BFF means "backend for frontend": a
  server that holds the login token so the browser never does.
- `BACKEND_MODE`: `live` by default. `mock` serves fake data.
- `UNIGUIDE_ENV`: `dev` by default. `prod` refuses mock mode.
- `SESSION_SECRET`: `${VAR:?message}` means compose refuses to start if it is unset.
- `mem_limit: 512m`.
- `depends_on: [backend]`: start order only. It does not wait for the backend to be
  healthy.

`backend` (lines 39-84):

- `build: ./backend`.
- `networks`: all of `net_edge, net_app, net_data, net_mcp`. It is the hub.
- No `ports`. The host cannot reach it. Only containers on its networks can.
- `UNIGUIDE_ENV` (45): controls whether the password-less dev login exists.
- `LLM_MODE` (46): `stub` by default, so a fresh clone spends nothing.
- `LLM_SPEND_CEILING_USD` (47): `0` by default, which refuses every live call.
- `LLM_PROVIDER`, `LLM_MODEL` (48-49): `openai` and `gpt-6-sol`.
- `LLM_API_KEY` (50): empty by default. Not required, so stub mode works.
- `LLM_REASONING_EFFORT` (51): `none`.
- `DB_HOST`, `DB_NAME` (52-53).
- Ten `DB_PASSWORD_*` (54-63), one per database role: `DISPATCH_RW`, `RETRIEVER`,
  `INDEXER`, `CATALOG_ADMIN`, `ADVISOR_RW`, `AUDIT_APPEND`, `FLAG_ADMIN`,
  `INGEST_WRITER`, `AUDIT_READER`, `SPEND_LEDGER`. All are required. There is no
  `MAIL_READER`: that one belongs to mail-mcp only.
- `LLM_KEY_BUCKET` (64): which budget the spend ledger charges.
- `QLLM_URL` (65): the worker's address on `net_app`.
- `CAPABILITY_SIGNING_KEY` (66): signs capability tokens and upload tokens.
- `MCP_HMAC_KEY` (67): signs the per-email capability. Shared with mail-mcp.
- `MAIL_MCP_URL` (68) and three `MAIL_MCP_TLS_*` paths (69-71): the CA certificate,
  and the client certificate and key that prove "I am tool dispatch".
- `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` (72-73): no model download at run time. A
  changed file on Hugging Face cannot reach us.
- `volumes` (74-76): models read-only, and `certs/dispatch` read-only. The backend
  never sees the CA private key or mail-mcp's private key.
- `mem_limit: 1g`.
- `healthcheck` (78-82): a Python one-liner calls `/healthz` every 10 s, 3 s timeout,
  5 retries. Python is used because the slim image has no `curl`.
- `depends_on postgres: service_healthy`: waits for the database.

`qllm-worker` (lines 86-99). This is the quarantine (TB-4, R8).

```yaml
    networks: [net_app]    # internal only: no internet, no DB, no MCP (TB-4, C-08)
    # No secrets in this service's environment, by design (invariant 4).
```

- `QLLM_MODE`: `model` runs real Qwen. `stub` returns a fixed answer.
- `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`.
- `QLLM_THREADS: ${QLLM_CPUS:-4}`: the number of math threads equals the CPU quota.
  Progress log: 12 threads on a 4-CPU quota were throttled and uploads timed out.
- `volumes`: models, read-only. Nothing else.
- `mem_limit: 8g`: the model needs about 7 GB in 32-bit floats.
- `cpus: ${QLLM_CPUS:-4}`: the CPU quota.

`mail-mcp` (lines 101-117):

- `networks: [net_mcp, net_data]`: it needs Mailpit and one database column.
- `MCP_HMAC_KEY`: to check each capability.
- `SMTP_HOST: mailpit`, `SMTP_PORT: "1025"`: mail can only go to the local sink.
- `DB_HOST`, `DB_PASSWORD_MAIL_READER`: a role that reads only ids and emails.
- `MAIL_MCP_TLS_CERT/KEY/CA`: its server certificate, and the CA used to demand a
  client certificate.
- `volumes: ./certs/mail-mcp:/certs:ro`.
- `mem_limit: 256m`.

`mailpit` (lines 119-128). Mailpit is a fake mail server that keeps mail for viewing.

- `image: axllent/mailpit:v1.21.4@sha256:...`: pinned by digest (SF-04). A digest is
  the hash of the image. A tag can be moved; a digest cannot.
- `networks: [net_mcp, net_mailui]`.
- `ports: 127.0.0.1:8025:8025`: the web page. SMTP port 1025 is not published.
- `read_only`, `cap_drop`, `no-new-privileges`, `tmpfs 32m`, `mem_limit 128m`,
  `restart`. It does not use the `hardened` block, so it has no `user:` and no
  `pids_limit`.

`postgres` (lines 130-162):

- `image: pgvector/pgvector:0.7.4-pg16@sha256:...` (SF-02). pgvector adds vector
  search to Postgres.
- `networks: [net_data]` only. No published port.
- `cap_drop: [ALL]` then `cap_add: [CHOWN, DAC_OVERRIDE, FOWNER, SETGID, SETUID]`: the
  official start script runs as root to take ownership of the data folder, then drops
  to the `postgres` user. These five powers are what that needs.
- `POSTGRES_DB`, `POSTGRES_PASSWORD` (superuser, required).
- Eleven `DB_PASSWORD_*` (141-151): used by `004_login.sh` and `007_login_ops.sh` to
  give each role a login. A missing password leaves that role unable to log in.
- `volumes`: data; `db/migrations` mounted as the init folder (read-only); the seed
  (read-only). `005_seed.sh` checks the seed's hashes before loading it.
- `mem_limit: 1g`.
- `healthcheck`: `pg_isready` every 5 s, 20 retries.

**Security notes**

- Removing `internal: true` from `net_app` would give a hijacked PDF parser the
  internet. It could send a student's syllabus anywhere.
- Adding a database password to `qllm-worker` would break invariant 4. VT-22 checks
  that the worker has no secret variables and only `net_app`.
- Publishing the backend port would let anyone on the host skip the BFF.

**Weak points**

- **Any container that shares a network with the backend can log in as anyone** while
  `UNIGUIDE_ENV=dev`. `POST /v1/auth/dev-login` takes only a username and does not
  check who is calling (`backend/app/api/auth.py` lines 75-85). The "Called only by
  the BFF" docstring is not enforced. `qllm-worker` (net_app), `mail-mcp` (net_data,
  net_mcp) and `mailpit` (net_mcp) can all reach `backend:8000`. A compromised parser
  or mail library could request an `admin1`, `admin2` or `advisor1` token. This was
  found by reading code and compose, not by running an exploit. It matters for the
  claim that a hijacked parser "reaches nothing". Fix ideas: a shared secret on that
  route, or a separate BFF-only network and listener.
- `QLLM_DTYPE` is read by `qllm_worker/model_inference.py` (line 241) and mentioned
  in the comment on line 98, but compose does not pass it to the container. Setting it
  in `.env` does nothing.
- `net_edge` and `net_mailui` are not internal, so frontend, backend and mailpit have
  outbound internet. The backend needs it for the model API. The others do not.
- The backend holds all ten role passwords and both signing keys. Separate database
  roles limit a SQL bug, not a full backend takeover.
- Only the worker has a CPU limit. Mailpit and Postgres have no `pids_limit`.
- Secrets are environment variables. Anyone with Docker access can read them with
  `docker inspect`.

**Check yourself**

- Why does the backend have no `ports` entry? So the only way in from the host is the
  BFF, which enforces cookies, CSRF checks and a route allow-list.
- What stops the Q-LLM sending data out? `net_app` is internal and it joins nothing
  else. What can it still reach? The backend, including dev login.
- Why is Postgres not `read_only`? It must write its data and run directories.

### `.env.example`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, C-14, T-08, T-23 ·
**Size:** 42 lines

**What it is for**
A template of every setting, with placeholders. The real `.env` is git-ignored. This
file lets the team share the list of names without sharing values.

**Connections**
Read by: `make env`, and the CI `verify` job (to build a throwaway `.env`).
Its names are used by `docker-compose.yml` and `scripts/verify-live.ps1`.

**Walkthrough** (variable by variable)

- `UNIGUIDE_ENV=dev` (line 4): `prod` turns off dev login and mock mode.
- `LLM_MODE=stub` (6): `live` calls the provider, `replay` plays recorded answers,
  `stub` returns a fixed fake.
- `LLM_SPEND_CEILING_USD=0` (8): the app's own money limit. Zero or less refuses all
  live calls (`ledger.py` raises `ceiling_zero`). This is "fail closed": when in
  doubt, refuse.
- `LLM_KEY_BUCKET=dev` (10): `dev`, `verify`, `demo`, `e2e` or `eval`. Anything else
  is refused.
- `LLM_PROVIDER=openai` (13): or `gemini`.
- `LLM_MODEL=gpt-6-sol` (14): must have a price in `limits/ledger.py`.
- `LLM_API_KEY=` (16): left empty. Typed in by a person.
- `LLM_REASONING_EFFORT=none` (18): OpenAI only. `none` also sends temperature 0.
- `QLLM_MODE=model` (21).
- `QLLM_CPUS=4` (23): sets both the CPU quota and the thread count.
- `BACKEND_MODE=live` (25).
- `POSTGRES_PASSWORD` (27): database superuser. Only Postgres receives it.
- `DB_PASSWORD_*` (28-38), one per role:
  - `INGEST_WRITER`: writes parsed syllabi (D1) and uploads.
  - `CATALOG_ADMIN`: applies approved catalog changes (D2).
  - `INDEXER`: writes the vector index (D3).
  - `RETRIEVER`: reads the index for one student.
  - `DISPATCH_RW`: runs tools, through the SQL rule functions.
  - `ADVISOR_RW`: advisor queue and decisions.
  - `AUDIT_APPEND`: inserts audit rows only.
  - `FLAG_ADMIN`: the kill switch.
  - `MAIL_READER`: mail-mcp reads recipient emails.
  - `AUDIT_READER`: reads the audit log.
  - `SPEND_LEDGER`: records model spend.
- `SESSION_SECRET` (40): signs the BFF session cookie. At least 32 characters.
- `CAPABILITY_SIGNING_KEY` (41): signs capability tokens. At least 32.
- `MCP_HMAC_KEY` (42): signs mail capabilities. At least 32.

**Security notes**
The literal `change-me` is refused by the code that uses the three keys
(`backend/app/security/keys.py`, `mail_mcp/capability.py`,
`frontend/lib/server/session.ts`). So a copied, unedited file cannot sign anything
with a guessable key.

**Weak points**

- The database passwords have no such check. `change-me` works as a database
  password. The progress log says mail-mcp refused to start on a placeholder
  database password, so mail-mcp checks it, but Postgres accepts it.
- `QLLM_DTYPE`, `VT_LIVE_RUNS` and `LLM_BASE_URL` are used by code but not listed.
- The code's own defaults are `gemini` and `gemini-3.5-flash`
  (`backend/app/llm/__init__.py` lines 72-75). Compose overrides them. A run outside
  compose without these variables uses a provider the team no longer uses.

**Check yourself**

- What happens with `LLM_MODE=live` and the default ceiling? Every model call is
  refused before it leaves the host.
- Why is `MAIL_READER` not given to the backend? Least privilege: the backend never
  needs to read recipient addresses to send mail.

### `Makefile`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-12, R9, R11 ·
**Size:** 78 lines

**What it is for**
Short names for long commands, so everyone runs the same thing. `make verify` is the
command behind the verification evidence in the report.

**Connections**
Calls: `scripts/dev_certs.sh`, `model_lock.py`, `check_pins.py`, `vt_report.py`,
`db/tests/run_smoke.sh`, `db/seed/generate.py`, pytest, Docker, uv, npm.

**Walkthrough**

- Variables (lines 2-4): `PY` is the Python to use (`?=` lets you override it).
  `VENV` is `.venv`. `UVC` is the lock command: `--universal` covers all platforms and
  `--generate-hashes` writes a hash for every package.
- `.PHONY` (6): these targets are commands, not files.
- `help` (8-9): prints each target that has a `##` comment.
- `env` (11-15): refuses if `.env` exists. Replaces every `=change-me` with
  `openssl rand -hex 24` (48 hex characters). `LLM_API_KEY=` stays empty.
- `certs` (17-18): runs `scripts/dev_certs.sh`. Needed before `make up`.
- `venv` (20-22): creates `.venv` and installs with `--require-hashes`. pip then
  refuses any file whose hash is not in the lock.
- `test` (24-25): backend unit tests.
- `test-worker` (27-31): separate `.venv-worker`, so PyMuPDF and torch never enter
  the backend environment. `--no-deps` stops pip adding anything not listed.
- `test-mail` (33-35): separate `.venv-mail`.
- `db-test` (37-39): schema smoke test, then seeded isolation tests, each in a
  throwaway Postgres.
- `index` (41-42): rebuild the vector index inside the running backend.
- `seed` (44-45): regenerate the synthetic data.
- `verify` (47-50): the control verification suite with `LLM_MODE=stub` and
  `VT_SUITE=backend`, then the pin gate, then the report.

```make
cd tests/verification && LLM_MODE=stub VT_SUITE=backend \
  ../../$(VENV)/bin/python -m pytest . -p vtplugin \
  -c ../../pytest.ini --rootdir ../.. -m "not live" -p no:cacheprovider
```

  (Wrapped here for reading.) `-p vtplugin` loads the result collector. `-m "not
  live"` skips tests that cost money. If pytest fails, make stops, so the report is
  not regenerated.
- `verify-live` (52-54): the same with `LLM_MODE=live`, `VT_SUITE=live`, `-m live`.
- `lock` (56-61): re-lock five requirement files.
- `audit` (63-66): `pip-audit` (checks packages against known advisories) on four
  locks, then `npm audit`.
- `models` (68-69): download the pinned models and check every hash.
- `up`, `down`, `logs` (71-78).

**Security notes**
`env` generating random secrets means no two laptops share keys and no default key
exists. `--require-hashes` is what stops a swapped package on the registry.

**Weak points**

- `test-mail` (line 34) installs `pytest==8.3.3` **without a hash**. That is the exact
  version SF-16 replaced because of advisory PYSEC-2026-1845. It breaks "nothing
  unpinned". CI does it correctly with the backend dev lock.
- `verify-live` does not read `.env` and does not set `LLM_KEY_BUCKET=verify`. Unless
  you export the key, ceiling and provider yourself, calls are refused or charged to
  `dev`. The help text says "uses the verify key". Only `scripts/verify-live.ps1`
  does that setup.
- `audit` says "same gates as CI" but omits `qllm_worker/dev-requirements.lock`.
- `lock` and `audit` ignore `ci/modelscan.lock`.
- `env` does not tighten the file permissions of `.env`.

**Check yourself**

- Why three virtual environments? The services pin different versions, and keeping
  the PDF and ML libraries out of the backend is part of the design.
- What does `make verify` cost? Nothing. The model is scripted.

## Repository rules and hygiene

### `.gitignore`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-05, T-23 ·
**Size:** 39 lines

**What it is for**
Lists files git must not track. It is the first guard against committing a secret or
a model file.

**Walkthrough**

- Lines 1-6: `.env`, `.env.*`, then `!.env.example` re-includes the template. `*.pem`
  and `*.key` cover certificates and private keys.
- Lines 8-14: `*.safetensors`, `*.bin`, `*.pt`, `*.pkl`, `*.gguf`, `models/cache/`.
  `.bin`, `.pt` and `.pkl` are usually pickle files. Loading a pickle can run code.
- Lines 16-21: Python caches and virtual environments.
- Lines 23-25: `node_modules/`, `.next/`.
- Lines 27-32: editor and build leftovers.
- Lines 34-36: `certs/` and `.venv-mail/`.
- Lines 38-39: `.pdf-profile/`, the temporary browser profile of `build_docs.py`.

**Security notes**
`.gitignore` only stops accidental `git add`. It does not remove a file already
committed and it can be overridden with `-f`. gitleaks in CI is the second guard.

### `.gitattributes`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, C-04, T-06 ·
**Size:** 8 lines

**What it is for**
Forces Unix line endings on every machine. Windows can silently turn LF into CRLF.
That changes file bytes, so seed hashes would fail, and shell scripts would break
inside Linux containers.

**Walkthrough**
Line 3 `* text=auto eol=lf`: detect text files and check them out with LF. Lines 4-8
mark `pdf`, `png`, `safetensors`, `woff2` and `jpg` as binary, so git never rewrites
them.

**Check yourself**
Which commit added it and why? `d43f5cd`: on Windows the seed manifest check failed.

### `.cursorrules`

**Owner:** Mostafa Abdelwahed (inventory row SC-31) · **Controls/threats:** C-03,
T-12, T-23 · **Size:** 30 lines

**What it is for**
Instructions that AI coding assistants load before working. It is part of the supply
chain: a poisoned rules file would steer every assistant session.

**Walkthrough**

- Lines 1-5: applies to Cursor, Copilot, Claude Code and others. Read
  IMPLEMENTATION.md first.
- Rule 1 (8-9): no secrets in code, tests, docs or commit messages.
- Rule 2 (10-15): the 3-point admission rule: the package exists, the name is exact,
  the maintainer is credible. This targets typosquats and "slopsquats" (a made-up
  name an AI suggests, which an attacker then registers).
- Rule 3 (16-18): pin everything.
- Rule 4 (19): no pickle weights, no `trust_remote_code=True` (which would run code
  shipped with a model).
- Rule 5 (20): no tool takes a student id, an email address or raw SQL; no approval
  tool.
- Rule 6 (21): bound parameters only. That means SQL values are sent separately from
  the SQL text, so input cannot become code.
- Rule 7 (22): model output only through the sanitizer.
- Rule 8 (23): all model calls go through `backend/app/llm/`.
- Rule 9 (24): never send raw syllabus text to the provider.
- Rule 10 (25-26): no commands against other people's systems, no publishing.
- Review gate (28-30): a human reviews every AI-written change before merge.

**Security notes**
A rules file is advice to a model, not enforcement. The enforcement is in the pin
gate, the tests, the SQL rules and the human reviewer.

**Weak points**

- Line 3 says `CLAUDE.md and AGENTS.md point here`. There is no `AGENTS.md`.
- The review gate is not enforced by GitHub. `main` has no branch protection (the API
  answers "Branch not protected").

### `CLAUDE.md`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-23 · **Size:** 5 lines

**What it is for**
The file Claude Code reads automatically. It points to `.cursorrules`,
`IMPLEMENTATION.md` and `plan.md`, so there is one set of rules, and it says not to
add Co-Authored-By trailers to commits.

**Weak points**
One early commit on `main` (`efd2f7c`) carries such a trailer.

### `.github/pull_request_template.md`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, C-05, T-12, T-23 ·
**Size:** 24 lines

**What it is for**
The form GitHub fills into every new pull request (PR). It turns the rules into a
checklist.

**Walkthrough**

- "What and why" (1-4): one module per PR, name the controls and threats.
- Checklist (6-13): named control, tests, nothing unpinned, no secrets, model calls
  through `llm/`, audit rows and kill switch before side effects, docs updated.
- Dependency table (15-19): the 3-point rule plus "suggested by an AI?".
- AI assistance (21-24): which assistant, what it could read, write and execute, and
  who reviewed.

**Weak points**
The repository has only two pull requests among about 75 commits. Most changes went
straight to `main`, so this checklist was not applied to them. Say this honestly if
asked about review.

## Continuous integration

### `.github/workflows/ci.yml`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, R9, R11, T-05, T-12,
T-14, T-19, T-24, T-25 · **Size:** 214 lines

**What it is for**
It runs every automated check on GitHub. 12 job definitions expand to 19 jobs,
because `images` runs 4 times and `pip-audit` 5 times.

**Connections**
Calls: `model_lock.py`, `check_pins.py`, `vt_report.py`, `aibom.py`,
`check_licenses.py`, `db/tests/run_smoke.sh`, pytest, npm, Docker.

**Walkthrough: the header** (lines 1-25)

```yaml
on:
  push:
    branches: [main]
  pull_request:
permissions:
  contents: read
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
env:
  LLM_MODE: stub
```

- Triggers: pushes to `main` and all pull requests. Never `pull_request_target`,
  which would run a stranger's PR with access to secrets (T-24).
- `permissions`: the job token can only read the code.
- `concurrency`: a newer run of the same branch cancels the older one.
- `LLM_MODE: stub`: CI never spends money and holds no model key.
- Every `uses:` is pinned to a 40-character commit SHA. A tag like `@v4` can be moved
  to malicious code; a commit SHA cannot.
- Every checkout sets `persist-credentials: false`, so the token is not left in
  `.git/config` where later steps could read it.

**Job `unit`** (28-40)

1. Checkout.
2. `setup-python` 3.12.
3. Install both backend locks with `--require-hashes --no-deps`.
4. Fetch and hash-check the small embedding model (some tests use real weights).
5. `pytest tests/unit`.

**Job `worker-unit`** (42-53): checkout, Python, install the worker locks, run
`qllm_worker/tests`. Separate job so PDF and ML libraries stay out of the backend
environment.

**Job `mail-mcp-unit`** (55-65): checkout, Python, install the mail lock plus the
backend dev lock (for pytest), run `mail_mcp/tests`.

**Job `pins`** (67-73): checkout, `python3 scripts/check_pins.py`. No install needed.

**Job `verify`** (75-96)

1. Checkout, Python.
2. Install backend locks.
3. Fetch bge-small (used by VT-05, 06, 07).
4. Make a `.env` with a fake 41-character value for every `change-me`. VT-22 reads
   the compose file and needs the variables to exist.
5. Run the suite in `tests/verification` with `-m "not live"`.
6. `vt_report.py`.
7. Upload `docs/evidence/verification/` as an artifact. `if: always()` uploads even
   when a test failed.

**Job `images`** (98-125). A matrix of `backend`, `frontend`, `qllm_worker`,
`mail_mcp`. `fail-fast: false` lets all four finish.

1. Checkout.
2. `docker build`.
3. Trivy (an image vulnerability scanner), run from an image pinned by digest:

```yaml
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock "$TRIVY" image --quiet
--severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 --scanners vuln ...
```

   It fails only on HIGH or CRITICAL findings **that have a fix**.
4. Trivy again in CycloneDX mode: writes that image's SBOM.
5. Upload the SBOM.

**Job `aibom-licences`** (127-139): `needs: images`. Download the four SBOMs, build
the AI-BOM, run the licence gate over all five, upload `sbom-all`.

**Job `modelscan`** (141-158)

1. Checkout, Python.
2. `pip install --require-hashes -r ci/modelscan.lock`.
3. Fetch the embedding model.
4. Run ModelScan (looks for dangerous code in model files). Exit 0 is "clean". Exit 3
   is "nothing scannable", which is expected for safetensors (a format that holds
   only numbers). Any other code fails.

**Job `db-smoke`** (160-168): schema, row-level security, rule functions and audit
chain on an empty database, then the same on the seeded one.

**Job `frontend`** (170-184): checkout, Node 20.20.2, `npm ci --ignore-scripts`
(installs exactly the lockfile and runs no package install scripts), type check,
build, `npm audit --audit-level=high`.

**Job `pip-audit`** (186-202): one job per lockfile, five in all, because services pin
different versions of the same package.

**Job `secrets`** (204-214): adds `pull-requests: read`, checks out the full history
(`fetch-depth: 0`) and runs gitleaks, which searches for key patterns. This is the
only job that receives a token in `env`.

**Security notes**

- A malicious PR cannot steal a model key, because CI has none.
- Removing `persist-credentials: false` would let a build script push with the token.
- Removing `--exit-code 1` would turn the Trivy gate into a report nobody reads.

**Weak points**

- **Nothing forces a green run before merge.** `main` is not protected. The header
  says "merge blocked on any failure"; that is a team habit, not a setting.
- Trivy scans only our four built images. The `postgres` and `mailpit` images are
  never scanned and have no package SBOM.
- Trivy ignores unfixed findings and Medium/Low. "0 findings" means 0 **fixable
  HIGH/CRITICAL**.
- The Trivy container gets the Docker socket, which is full control of the runner's
  Docker. The digest pin is what we trust.
- ModelScan in CI scans only the embedding model, never the 3 GB Qwen weights
  (DV-15). With safetensors only it exits 3, so in practice nothing is scanned.
- `ci/modelscan.lock` itself is not audited by any job.
- A skipped test does not fail `verify` (see `vt_report.py`).

**Check yourself**

- Why 19 jobs from 12 definitions? Matrices: 4 images and 5 lockfiles.
- Why is a SHA pin better than a tag? Tags are movable pointers.
- Does a red job stop a push to `main`? No. It only shows red.

### `pytest.ini`

**Owner:** Mikhael Khalil · **Controls/threats:** R9 · **Size:** 8 lines

**What it is for**
Settings for the test runner.

- `pythonpath = backend`: tests can `import app`.
- `testpaths = tests/unit`: plain `pytest` runs unit tests only.
- `addopts = -q --strict-markers`: quiet, and a misspelled marker is an error.
  Without that, a typo in `live` could let a paid test run in CI.
- Markers: `live` (calls the real provider) and `model` (needs Qwen weights).

### `ci/modelscan.in`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-05 · **Size:** 3 lines

The input for the scanner's lock: `modelscan==0.8.8`. The comments say it is CI only,
never in an app image, and admitted on 2026-12-07 (see the admission log).

### `ci/modelscan.lock`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-05, T-12 ·
**Size:** 96 lines

The full resolved list with hashes, generated by `uv pip compile`. Eight packages:
`click`, `markdown-it-py`, `mdurl`, `modelscan`, `numpy`, `pygments`, `rich`,
`tomlkit`. Used by the CI `modelscan` job.

**Weak points**
`check_pins.py` only looks at files matching `*requirements*.lock`, so this file is
not checked. It is also outside `pip-audit`, the SBOMs and the licence gate.

## Supply-chain scripts

### `scripts/check_pins.py`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-12, T-14 ·
**Size:** 82 lines

**What it is for**
Fails the build if something is pulled without an exact pin. Standard library only,
so it runs before anything is installed and adds no supply chain of its own.

**Connections**
Called by: CI `pins`, `make verify`, VT-12 and VT-14.

**Walkthrough**

- `SHA40`, `DIGEST`, `EXACT_NPM` (22-24): patterns for a commit SHA, an image digest
  and an exact `x.y.z` version.
- `check(root)` (27-69) collects findings:
  - Workflows (29-36): each `uses:` line must end in `@<40 hex>`. Local `./` actions
    are allowed.
  - Dockerfiles (37-43): each `FROM` needs a digest, except `scratch`.
  - Compose files in the root (44-48): each `image:` needs a digest.
  - Lockfiles (49-60): split into blocks and require `==` and a hash.

```python
for block in re.split(r"\n(?=[A-Za-z0-9_.\[\]-]+==)", text):
    first = block.strip().splitlines()[0] if block.strip() else ""
    ...
    if "==" not in first:
        bad.append(...)
    elif "--hash=sha256:" not in block:
        bad.append(...)
```

  - `package.json` (61-68): every dependency and override must be exact. `^1.2.3`
    would allow silent upgrades.
- `main` (72-78): prints `UNPINNED ...` lines and exits 1 if any.

**Security notes**
VT-14 plants four unpinned items and expects exactly four findings. That proves the
gate can fail, which a gate that has only ever passed does not prove.

**Weak points**

- The lock check splits only before lines containing `name==`. A line such as
  `evil>=1` or `torch @ https://...` is glued onto the previous block and inherits
  that block's hash. A test file with an unpinned, unhashed `evil>=1` and an unhashed
  URL requirement returned `pin check: OK`. The real `qllm_worker/requirements.lock`
  has two `torch @` lines. They have hashes today, but this script would not notice
  if they lost them. pip's `--require-hashes` at install time still would.
- Not checked: `ci/modelscan.lock`; the Trivy image in `ci.yml` `env`; image strings
  in `db/tests/run_smoke.sh` and test code; `COPY --from=<image>`; compose files in
  subfolders; commands in docs (the runbook uses a bare `alpine` image).

**Check yourself**

- Why exact npm versions as well as a lockfile? The lockfile can be regenerated; an
  exact manifest stops the regeneration from moving versions.
- If the script has a gap, what still protects installs? `pip --require-hashes` and
  `npm ci`.

### `scripts/check_licenses.py`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-19 · **Size:** 123 lines

**What it is for**
Stops a dependency or model with an unacceptable licence from entering. An allow-list
means: anything not listed fails.

**Connections**
Called by: CI `aibom-licences`, VT-19. Reads: `*.cdx.json` and
`docs/sbom/licence-exceptions.json`.

**Walkthrough**

- `ALLOW` (24-28): permissive licences (MIT, Apache-2.0, BSD, ISC, MPL-2.0 and
  others) plus two of our own labels.
- `GATED_PURL` (29): a purl (package URL) such as `pkg:pypi/...` names a package and
  its source. Only `pypi`, `npm` and `huggingface` are gated.
- `ALIASES`, `_norm` (31-43): maps free text like "apache 2.0" to the standard SPDX
  id.
- `expressions` (46-55): collects each licence entry as a string.
- `_split_top` (58-67): splits on `OR` or `AND` only outside brackets.
- `satisfied` (70-81): `OR` needs one allowed branch; `AND` needs all; `X WITH y` is
  judged as `X`.
- `gated` (84-85): models and datasets, plus the three purl types.
- `check` (88-109): builds the exception set from `(component, licence)`; `*` excepts
  everything for a component. A component with no licence is `UNKNOWN` and fails
  unless excepted. Returns findings and the count checked.
- `main` (112-119): default input is all of `docs/sbom/*.cdx.json`. Exit 1 on any
  finding. On the committed files it reports OK, 201 gated components.

**Security notes**
Failing on `UNKNOWN` is the fail-closed choice. A package that hides its licence does
not slip through.

**Weak points**

- **Bracket bug.** `satisfied` strips the first and last bracket whenever the string
  starts with `(` and ends with `)`, even if they are not a pair. The call
  `satisfied("(MIT OR Apache-2.0) AND (GPL-3.0-only)", ok)` returns `True`. It should
  be `False`. A reversed order, `GPL-3.0-only AND (MIT OR Apache-2.0)`, correctly
  returns `False`.
- Exceptions match on name and licence only. The `scope` and version fields are
  ignored, so the PyMuPDF exception "qllm-worker only" would also pass it in the
  backend. The `pymupdf` row uses `*`, which accepts any licence.
- Operating system packages are not gated (the docstring says so).

**Check yourself**

- Why is PyMuPDF (AGPL) accepted? A recorded exception: it runs only in the
  quarantined worker and nothing is distributed. Is scope enforced? No.

### `scripts/aibom.py`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, R11, T-05, T-10, T-19 ·
**Size:** 152 lines

**What it is for**
Image scanners cannot see which model weights, datasets or hosted APIs we use. This
writes them into a CycloneDX 1.6 file. It is also how you answer "are we affected?"
for a model.

**Connections**
Calls: `model_lock.load_lock`. Reads: `models/models.lock.yaml`, `db/seed/out/`,
every `*/Dockerfile`, `docker-compose.yml`, `backend/app/dispatch/mcp_client.py`,
`mail_mcp/requirements.lock`. Writes: `docs/sbom/aibom.cdx.json` by default.
Called by: CI, VT-19.

**Walkthrough**

- `MCP_PIN_FILE` (33).
- `_models` (36-59): one component per model: Hugging Face repo, commit, licence,
  every file's SHA-256, role, and a short "model card". The top hash is the weights
  file.
- `_data` (62-81): the seed SQL and the topic list, with their hashes, the generator
  file's hash and the random seed.
- `_images` (84-97): finds every `FROM x@sha256:` and `image: x@sha256:` and records
  where each is used.
- `_mcp` (100-120): reads the frozen tool-definition hash and the FastMCP version;
  adds two services, the OpenAI API and our mail tool.
- `build` (123-137): timestamp from `SOURCE_DATE_EPOCH`, else a fixed date. The
  serial number is derived from the components, so the same input gives the same
  file. Deterministic output means a diff shows a real change.
- `main` (140-148).

Running it on this commit reproduces the committed file byte for byte.

**Weak points**

- The date is hard-coded to 2026-12-07 (line 125). The docstring says "no
  timestamps".
- The OpenAI model name comes from the `LLM_MODEL` environment variable (line 111),
  so the file depends on who runs it. The service is always labelled OpenAI, even if
  `LLM_PROVIDER=gemini`.
- The serial number covers components only (line 128). Changing the model service
  does not change it.
- VT-19 runs this script with no `--out`, so `make verify` rewrites the committed
  file as a side effect.

### `scripts/dev_certs.sh`

**Owner:** Mostafa Abdelwahed with Kirollos Mounir · **Controls/threats:** C-13,
T-10, T-15, TB-7 · **Size:** 44 lines

**What it is for**
Makes a private certificate authority (CA) and two certificates, so tool dispatch and
mail-mcp can prove who they are to each other. Without them the mail path cannot
start.

**Connections**
Called by: `make certs`. Writes: `certs/` (git-ignored), mounted by compose.

**Walkthrough**

- Lines 8-9: stop on any error; move to the repo root.
- Lines 11-14: if `certs/dispatch/ca.pem` exists, do nothing unless `FORCE=1`.
- Line 15: delete and recreate. `umask 077` makes new files private.
- Line 16: stops Git Bash on Windows rewriting `/CN=` as a path.
- Lines 18-21: the CA key (elliptic curve P-256) and certificate, valid 365 days.
  `pathlen:0` means it cannot create further CAs.
- `issue` (23-32): key, signing request, certificate valid 90 days.

```sh
issue mail-mcp "DNS:mail-mcp,DNS:localhost" serverAuth
issue tool-dispatch "DNS:tool-dispatch" clientAuth
```

  The usage field matters. A client certificate cannot be used to pose as the server.
- Lines 36-40: move each key into the folder of the only container that needs it.
- Lines 42-43: make mounted files readable by UID 10001; lock the CA key to the owner.

**Security notes**
The CA key is never mounted. If it were, a compromised container could issue itself
any identity.

**Weak points**

- Line 42 sets mode 644 on the two private keys, so any user on the host can read
  them. The comment explains why (the container user must read them). Acceptable for
  a dev CA only.
- No revocation and no rotation reminder. Certificates expire after 90 days and the
  script will not renew them without `FORCE=1`.

**Check yourself**
Why do we need the HMAC capability if we already have mTLS? mTLS proves which service
is connected. The capability proves this exact email was approved by dispatch.

## Evidence scripts

### `scripts/vt_report.py`

**Owner:** Mikhael Khalil · **Controls/threats:** R9, brief section 5.4 ·
**Size:** 48 lines

**What it is for**
Turns the raw JSON from the verification tests into the table in
`docs/evidence/verification/results.md`. VT means verification test.

**Connections**
Reads every `*.json` in that folder (written by `tests/verification/vtplugin.py`).
Called by: `make verify`, `make verify-live`, CI, `verify-live.ps1`.

**Walkthrough**

- `esc` (18-19): escapes `|` and newlines so canary text cannot break the table.
- `main` (22-44): load all suites, fail if none; add the suite name to each row; sort
  by threat; write a summary line per suite and one table row per result. Returns 1
  if any result is `fail`.

**Weak points**

- Only `fail` counts (line 29). A `skipped` test returns success. VT-05 is skipped if
  the model is not downloaded.
- It merges whatever JSON files exist. After `make verify`, the table still includes
  the older committed `live.json`. Check the commit and date printed per suite.

### `scripts/fill_traceability.py`

**Owner:** Mikhael Khalil · **Controls/threats:** all of T-01 to T-22 ·
**Size:** 142 lines

**What it is for**
Fills columns G to J of the traceability matrix (where each control is, which test,
what result, what risk remains). A one-off developer tool.

**Connections**
Reads: `../UniGuide_AI_Appendix_A_and_D.xlsx` (the Milestone 1 file, **outside the
repository**), the verification JSON, `docs/remediation-log.md`. Writes:
`docs/traceability/UniGuide_AI_Appendix_A_and_D_M2.xlsx`. Needs `openpyxl`.

**Walkthrough**

- Lines 11-18: copy the M1 workbook and load results by VT id.
- `IMPL` (20-38): hand-written code locations per control.
- `VT_FOR` (39-44): which tests give evidence for each threat.
- `EXTRA` (45-55): evidence from other suites.
- `RESIDUAL` (56-79): hand-written remaining risk per threat.
- Lines 81-113: for each threat row, write G (location), H (test and canary), I
  (result) and J (residual).
- Lines 117-142: add six inventory rows (SC-32 to SC-37) and copy the remediation log
  table into a new sheet.

**Weak points**

- For rows with no VT it writes a pass without reading any result (lines 102-103):

```python
if not res_parts and (tid, cid) in EXTRA:
    res_parts.append("Pass (unit/worker/mail-mcp suites; see column H)")
```

  This affects the T-13, T-16 and T-21 rows. "Pass" there is a typed claim.
- Results are per threat, not per control. Every control row of T-01 shows the same
  VT results, even for a control that test does not exercise.
- The committed workbook contains C-09 wording ("Model-level: model resisted...")
  that this script does not produce, so it was edited after generation. Re-running
  would overwrite that edit.
- Line 125 still adds the Gemini API as SC-36.
- A clone cannot run it: the source workbook is not in git.

### `scripts/verify-live.ps1`

**Owner:** Kirollos Mounir · **Controls/threats:** C-09, T-01, T-07, T-17, T-20 ·
**Size:** 42 lines

**What it is for**
The Windows version of `make verify-live`: runs the injection canaries many times
against the real model and records how often the model resists. It costs money.

**Walkthrough**

- Lines 6-11: stop on errors; check Docker and Python 3.12.
- Lines 13-18: create `.venv` once with hash-checked installs.
- Lines 20-27: load `.env` into this process only. Values are not printed.
- Lines 28-32: force `LLM_MODE=live`, `VT_SUITE=live`, `LLM_KEY_BUCKET=verify`,
  default 20 runs, and stop if there is no key.
- Line 33: prints model and ceiling (never the key).
- Lines 35-42: run `pytest -m live`, always write the report, exit with pytest's code.

**Weak points**

- It does more than `make verify-live` (loads `.env`, sets the bucket), so the two
  are not equivalent in practice.
- The ledger lives in a throwaway database, so the ceiling restarts at zero on each
  run. The provider's own hard limit is the real cap across runs.
- The result file does not record which model answered.

## Check yourself: the whole chapter

1. **Name the pins.** Python by version and hash, npm by exact version and lockfile,
   images by digest, actions by commit SHA, models by commit and per-file SHA-256.
2. **Which gate catches which attack?** Moved action tag: SHA pin and `check_pins`.
   Swapped package: lock hashes. Known CVE: pip-audit, npm audit, Trivy. Leaked key:
   gitleaks. Malicious model file: hash check and safetensors only. Bad licence:
   `check_licenses`.
3. **What is not enforced?** Branch protection, review, and scanning of the postgres
   and mailpit images.
4. **What would you fix first?** The unauthenticated dev login reachable from the
   quarantine and mail containers, then branch protection, then the two gate bugs.
