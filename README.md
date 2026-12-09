# UniGuide AI

Advising and registration agent for the fictional Nile Valley Technical University (AI Security, Milestone 2). **All data is synthetic.** Mail goes only to a local Mailpit sink.

Security documentation: [threat-model deviations](docs/deviations.md) · [verification results](docs/evidence/verification/results.md) · [traceability matrix + inventory + remediation log](docs/traceability/) · [SBOM / AI-BOM](docs/sbom/) · [runbook](docs/runbook.md) · [system card](docs/system_card.md) · [AI-assisted development policy](docs/ai-assisted-development.md)

**Start here:** read [IMPLEMENTATION.md](IMPLEMENTATION.md) in full before writing code. The schedule and owners are in [plan.md](plan.md), and AI-assistant rules are in [.cursorrules](.cursorrules).

## Run it locally

Requirements: Docker with Compose v2 (about 10 GB free RAM for the stack: the Q-LLM worker alone uses ~7 GB), Python 3.12,
[uv](https://github.com/astral-sh/uv), Node 20, openssl.

```bash
make env       # writes .env with random local secrets (git-ignored)
make certs     # dev CA + mTLS certs for Tool dispatch <-> mail-mcp (git-ignored certs/)
make models    # fetch + hash-verify the pinned models (~3.2 GB into models/cache/, git-ignored)
make up        # build + start the stack (postgres, mailpit, mail-mcp, qllm-worker, backend, frontend)
make index     # embed the catalog + stored syllabi into D3 (inside the backend container)
```

- Portal: http://127.0.0.1:3000. Development sign-in with the synthetic accounts below (dev only: the sign-in route is a 404 when `UNIGUIDE_ENV=prod`). Five wrong passwords for one username lock it for 5 minutes.

| Username | Password | Role | Identity |
|---|---|---|---|
| `malek` | `Malek#Demo-2026` | student | 2026014, the walk-through student |
| `nour` | `Nour#Demo-2026` | student | 2026002, the second student (isolation tests) |
| `advisor1` | `Advisor#Demo-2026` | advisor | ADV001, advisor of both students |
| `admin1` | `Admin1#Demo-2026` | admin | ADM001 (MFA is a stub in dev) |
| `admin2` | `Admin2#Demo-2026` | admin | ADM002 |

  These are public demo passwords for fake accounts. The backend keeps only scrypt hashes (`backend/app/security/sso.py`); the mock mode (`BACKEND_MODE=mock`) uses the same passwords. Do not reuse them anywhere real.
- Captured email (Mailpit): http://127.0.0.1:8025
- The backend and the worker are not published to the host. Only the Next.js BFF reaches the backend.
- Seed data is generated deterministically (`make seed`, `SEED=2026`) and verified against its SHA-256 manifest when the database
  first starts (`db/migrations/005_seed.sh`). All data is synthetic.
- The agent model: put the provider key in `.env` as `LLM_API_KEY=`, set `LLM_PROVIDER` (`openai` or `gemini`) and
  `LLM_MODEL` to a model listed in `backend/app/limits/ledger.py` (any other model is refused), set `LLM_MODE=live` and a spend
  ceiling (`LLM_SPEND_CEILING_USD=5`), then `docker compose up -d backend`. Without a key the agent runs in `stub` mode (fixed
  reply), and every other path (uploads, advisor, admin, mail) still works.
- `SESSION_SECRET`, `CAPABILITY_SIGNING_KEY` and `MCP_HMAC_KEY` must be at least 32 characters; the sign-in page fails with
  "Something went wrong" otherwise. `make env` generates 48-character values. Database passwords are fixed when the database
  volume is first created: if you change them later, reset the local database with `docker compose down -v` and start again.
- The first syllabus upload after start waits for the Q-LLM to finish loading (about a minute on CPU).

## Tests and evidence (one command each)

```bash
make venv && make test      # backend unit tests (no network, no model calls)
make test-worker            # Q-LLM worker: extraction, hidden-text stripping, model loader integrity
make test-mail              # mail-mcp: capability verifier, frozen tool definition, SMTP allow-list
make db-test                # schema / RLS / rule functions / audit chain smoke test + seeded isolation tests
make verify                 # control verification suite (VT-xx) on a throwaway seeded Postgres; writes docs/evidence/verification/results.md
make verify-live            # model-level C-09 runs against the real provider (needs LLM_API_KEY; costs a little)
```

On Windows without `make`, run the commands from the Makefile in Git Bash (use `.venv/Scripts/python.exe` for `.venv/bin/python`).
The stack itself runs from PowerShell with Docker Desktop (WSL 2 backend; give WSL at least 12 GB in `%UserProfile%\.wslconfig`
on a 16 GB machine):

```powershell
bash scripts/dev_certs.sh                            # make certs
python scripts/model_lock.py fetch                   # make models (~3.2 GB, one time; an interrupted file restarts)
docker compose up -d --build                         # make up
docker compose exec backend python -m app.indexer    # make index
docker compose ps
```
UI without the backend: `cd frontend && npm ci && npm run build && BACKEND_MODE=mock SESSION_SECRET=<32+ chars> npm start`.
Mock mode does not implement the controls.

## Layout

| Path | What | Owner |
|---|---|---|
| `frontend/` | Next.js BFF + portal, advisor and admin pages; `lib/sanitize.ts`; nonce CSP in `middleware.ts` | Salma (sanitizer: Kareem) |
| `backend/app/contracts/` | Phase 0 contracts as code (tools, errors, capability, audit, syllabus, context, retrieval) | per contract |
| `backend/app/{security,harness,dispatch,ingest,indexer,retrieval,cms,advisor,audit,limits,llm}/` | modules per IMPLEMENTATION.md §4 | see each `__init__.py` |
| `qllm_worker/` | quarantined Q-LLM parser (TB-4) | Kirollos |
| `mail_mcp/` | mail-only MCP server | Kirollos |
| `db/migrations/` | schema, rule functions, roles, RLS, audit chain | Kareem |
| `db/tests/` | DB smoke test | Kareem |
| `models/models.lock.yaml`, `scripts/model_lock.py` | model pins + verification | Mostafa |
| `tests/unit`, `tests/verification` | unit tests; one control verification test per Critical/High threat | all |
| `docs/` | decisions, deviations, remediation log (SF-xx), admission log, progress, evidence | all |

## Tracking

- [docs/progress.md](docs/progress.md): add a line for every meaningful change.
- [docs/decisions.md](docs/decisions.md): team decisions. Don't change these alone.
- [docs/deviations.md](docs/deviations.md): divergences from M1.
- [docs/remediation-log.md](docs/remediation-log.md): supply-chain findings (SF-xx) with before/after evidence.
- [docs/admission-log.md](docs/admission-log.md): the 3-point check for every new dependency.

## Security contact
See the responsible-disclosure statement in [docs/disclosure.md](docs/disclosure.md) and the system card in [docs/system_card.md](docs/system_card.md).
