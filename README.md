# UniGuide AI

Advising and registration agent for the fictional Nile Valley Technical University (AI Security, Milestone 2). **All data is synthetic.** Mail goes only to a local Mailpit sink.

**Start here:** read [IMPLEMENTATION.md](IMPLEMENTATION.md) in full before writing code. The schedule and owners are in [plan.md](plan.md), and AI-assistant rules are in [.cursorrules](.cursorrules).

## Run it locally

Requirements: Docker with Compose v2, Python 3.12, [uv](https://github.com/astral-sh/uv), Node 20.

```bash
make env       # writes .env with random local secrets (git-ignored); add your dev OpenAI key only if you need live mode
make venv      # .venv from hash-locked requirements
make test      # unit tests
make db-test   # schema / RLS / enrollment rules / audit chain smoke test in a throwaway Postgres
make up        # build + start the stack
```

- Portal: http://127.0.0.1:3000
- Captured email (Mailpit): http://127.0.0.1:8025
- The backend isn't published to the host. Only the Next.js BFF reaches it.
- UI without the backend: `cd frontend && npm ci && npm run build && BACKEND_MODE=mock SESSION_SECRET=<32+ chars> npm start` (use a production build: `npm run dev` injects inline styles that the nonce CSP blocks). Mock users: `malek`, `nour` (students), `advisor1`, `admin1`, `admin2`. Mock mode does not implement the real controls; verification tests run against the real backend.

The local models (Qwen2.5-1.5B-Instruct, bge-small-en-v1.5) are fetched and hash-verified with `make models`. That downloads about 3.2 GB into `models/cache/`, which is git-ignored. Services load them offline.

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
