# UniGuide AI

A secure, agentic advising and registration assistant for the fictional Nile Valley Technical University.
Students ask about courses, register, drop sections, upload syllabi for transfer credit and file petitions.
Advisors decide petitions. Admins manage the catalog and can stop every agent action with one switch.

Its security rests on one rule: **the model proposes, code disposes.** The language model can only propose a tool call.
A policy guard, single-use capability tokens, SQL rule functions and row-level security decide whether anything happens.

AI Security, Fall 2026, capstone project, Milestone 2. **All data is synthetic**, and email goes only to a local Mailpit sink.

## Deliverables

| Deliverable | Where |
|---|---|
| Final Security Report | [PDF](docs/UniGuide-AI-Final-Security-Report.pdf) · [Word](docs/UniGuide-AI-Final-Security-Report.docx) |
| Traceability matrix, supply-chain inventory and remediation log | [docs/UniGuide_AI_Appendix_A_and_D_M2.xlsx](docs/UniGuide_AI_Appendix_A_and_D_M2.xlsx) |
| SBOMs and AI-BOM (generated in CI on every build) | [docs/sbom/](docs/sbom/) |
| System card | [docs/system_card.md](docs/system_card.md) |
| Control verification results | [docs/evidence/verification/results.md](docs/evidence/verification/results.md) |
| Presentation slides | [docs/UniGuide-AI-M2-Slides.pdf](docs/UniGuide-AI-M2-Slides.pdf) |
| Demo videos | [docs/demo/video/](docs/demo/video/) |

Every document in `docs/` is listed with a one-line description in [docs/README.md](docs/README.md).

## Run it locally

You need Docker with Compose v2 (about 10 GB of free RAM, the parser model alone uses about 7 GB), Python 3.12,
[uv](https://github.com/astral-sh/uv), Node 20 and openssl.

```bash
make env       # write .env with random local secrets (git-ignored)
make certs     # development CA and mTLS certificates for the mail server (git-ignored)
make models    # fetch and hash-verify the pinned models, about 3.2 GB (git-ignored)
make up        # build and start postgres, mailpit, mail-mcp, qllm-worker, backend and frontend
make index     # embed the catalog and stored syllabi
```

Then open the portal at http://127.0.0.1:3000 and the captured email at http://127.0.0.1:8025.

**Windows.** Run the stack from PowerShell with Docker Desktop (WSL 2, give WSL at least 12 GB in `%UserProfile%\.wslconfig`):

```powershell
bash scripts/dev_certs.sh
python scripts/model_lock.py fetch
docker compose up -d --build
docker compose exec backend python -m app.indexer
```

The other `make` targets can be run from Git Bash, using `.venv/Scripts/python.exe` where the Makefile says `.venv/bin/python`.

### Demo accounts

Public passwords for synthetic accounts. The backend stores only scrypt hashes, and five wrong passwords lock a username for 5 minutes.
Development sign-in is disabled when `UNIGUIDE_ENV=prod`.

| Username | Password | Role |
|---|---|---|
| `malek` | `Malek#Demo-2026` | Student 2026014, the walk-through student |
| `nour` | `Nour#Demo-2026` | Student 2026002, used in the isolation tests |
| `advisor1` | `Advisor#Demo-2026` | Advisor of both students |
| `admin1` | `Admin1#Demo-2026` | Admin (MFA is a stub in development) |
| `admin2` | `Admin2#Demo-2026` | Second admin for two-person catalog changes |

### Configuration notes

- **Agent model.** Put the provider key in `.env` as `LLM_API_KEY`, set `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-6-sol`,
  `LLM_MODE=live` and a spend ceiling such as `LLM_SPEND_CEILING_USD=5`, then run `docker compose up -d backend`.
  Only models priced in `backend/app/limits/ledger.py` are accepted. Without a key the agent runs in stub mode, and
  uploads, advisor, admin and email still work.
- **Secrets.** `SESSION_SECRET`, `CAPABILITY_SIGNING_KEY` and `MCP_HMAC_KEY` must be at least 32 characters (`make env`
  writes 48). Database passwords are fixed when the volume is created, so after changing them run `docker compose down -v`.
- **Seed data** is generated deterministically (`SEED=2026`) and checked against its SHA-256 manifest on first start.
- **First upload.** The first syllabus upload after start waits for the parser model to load, about a minute on CPU.
- **UI only.** `cd frontend && npm ci && npm run build && BACKEND_MODE=mock SESSION_SECRET=<32+ chars> npm start`.
  Mock mode does not implement the security controls.

## Tests and evidence

| Command | What it runs |
|---|---|
| `make test` | Backend unit tests, no network and no model calls |
| `make test-worker` | Parser worker: extraction, hidden-text stripping, model integrity checks |
| `make test-mail` | Mail server: capability verifier, frozen tool definition, SMTP allow-list |
| `make db-test` | Schema, RLS, rule functions and audit chain, plus seeded isolation checks |
| `make verify` | Control verification suite (one test per Critical and High threat) on a throwaway seeded database |
| `make verify-live` | Model-level C-09 runs against the real provider (needs `LLM_API_KEY`, costs under $1). On Windows: `scripts\verify-live.ps1` |

`make verify` and `make verify-live` write [docs/evidence/verification/results.md](docs/evidence/verification/results.md).
CI runs the unit suites, the verification suite and the supply-chain gates on every push ([.github/workflows/ci.yml](.github/workflows/ci.yml)).

## Repository layout

| Path | Contents |
|---|---|
| `frontend/` | Next.js portal and BFF: student, advisor and admin pages, sanitizer, nonce CSP |
| `backend/app/` | FastAPI backend: security, harness (agent loop and policy guard), dispatch, ingest, retrieval, advisor, catalog, audit, limits, LLM wrapper |
| `qllm_worker/` | Quarantined syllabus parser (PyMuPDF and Qwen2.5-1.5B), no network, no secrets |
| `mail_mcp/` | Mail-only MCP server with mTLS and per-call HMAC capabilities |
| `db/` | Migrations (schema, rule functions, roles, RLS, audit chain), seed generator and database tests |
| `models/` | Model pins with per-file SHA-256 |
| `tests/` | Unit tests and the control verification suite |
| `scripts/` | Pin, licence and AI-BOM gates, report generators, demo and screenshot recorders |
| `docs/` | Report, matrix, system card, logs and evidence (see [docs/README.md](docs/README.md)) |

## Team

| Member | Role |
|---|---|
| Salma El Marakby | Product Owner |
| Mikhael Khalil | Security Architect |
| Kirollos Mounir | Agent and LLM Engineer |
| Kareem Rashed | Data and Retrieval Engineer |
| Mostafa Abdelwahed | Platform and DevSecOps |

Contributors: read [IMPLEMENTATION.md](IMPLEMENTATION.md) before writing code. The schedule is in [plan.md](plan.md), and the rules for
AI assistants are in [.cursorrules](.cursorrules).

## Reporting a vulnerability

See the responsible-disclosure statement in [docs/disclosure.md](docs/disclosure.md).
