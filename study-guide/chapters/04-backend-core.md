# Backend core: app, API, identity, contracts, audit

## How this part works

The backend is one Python web service built with FastAPI (a framework that maps
HTTP requests to Python functions). It runs as a single process under uvicorn (the
program that accepts network connections and hands them to FastAPI). It is not
published to the host machine. Only the Next.js server calls it. We call that server
the BFF ("backend for frontend"): the browser talks to the BFF, and the BFF talks to
this service.

This chapter covers the skeleton that every other backend part hangs on:

- **App core** (`main.py`, `config.py`, `db.py`): start-up, settings, database
  connections.
- **API** (`api/`): the HTTP routes. They check who is calling, validate the body,
  and hand over to a service module.
- **Security** (`security/`): login tokens, per-call capability tokens, the upload
  token, the email capability, and the keys behind them.
- **Contracts** (`contracts/`): the shared data shapes. Two modules that never import
  each other still agree because both import the same contract.
- **Audit** (`audit/`): writes, verifies and watches the tamper-evident log (D5).
- **Build files**: the Dockerfile and the locked dependency lists.

Four kinds of token or proof appear. Learn this table first.

| Name | Who makes it | Who checks it | Lifetime |
|---|---|---|---|
| Login JWT (RS256) | `security/sso.py` | `security/sso.py` | 30 min |
| Capability token (HS256) | policy guard | tool dispatch | 60 s, once |
| Upload (OBO) token (HS256) | ingest | ingest | 5 min, once |
| MCP capability (HMAC) | tool dispatch | mail-mcp | 60 s, once |

A **JWT** (JSON Web Token) is a small JSON object plus a signature. Anyone can read
it. Only a key holder can create or change it. The fields inside are called
**claims**. **HMAC** is a signature made with one shared secret: the same key signs
and checks. **RS256** uses a key pair: the private key signs, the public key can only
check. **OBO** means "on behalf of": a token that lets a later step act for the user.

```
  Browser
     |  session cookie (no JWT in the browser)
     v
  Next.js BFF  --- Authorization: Bearer <login JWT> --->  FastAPI  main.py
                                                              |
              +-----------------------------------------------+
              v
        api/  auth.py -> security/verify_request -> sso.Verifier
              |
     +--------+-------------+----------------------+
     v                      v                      v
  chat.py               uploads.py             portal.py
     |                      |                      |
  harness loop          ingest service      advisor / cms / killswitch
     |                  (upload token)             |
  policy guard ----> audit/writer: 'proposal'      |
     | capability token                            |
  tool dispatch ---> audit/writer: 'result'        |
     |        \                                    |
     |         \--MCP capability--> mail-mcp       |
     v                                             v
  db.py  (one Postgres role per component, row-level security)
     |
  Postgres: audit_log (D5) <--- audit/verify.py ---- admin audit page, CLI
```

Follow one request. A student types "register me in CSCE-3401-01".

1. The BFF sends `POST /v1/chat` with the student's login JWT in a header.
2. `api/chat.py` depends on `require_student`. That calls
   `security.verify_request`, which checks the signature and the claims and returns
   a `Principal` (who is calling).
3. The rate limiter counts the request. The harness runs the model.
4. The model proposes `register_section`. The policy guard validates the arguments
   against `contracts/tools.py`, mints a capability token with
   `security/tokens.py`, and writes a `proposal` audit row.
5. Tool dispatch verifies the token, runs the database function as the
   `dispatch_rw` role with the student ID taken from the token, and writes a
   `result` audit row.

The central rule is **invariant 3**: identity comes from the verified token only. It
is never read from the request body, the message text or the model output. You can
check this rule in almost every file below.

Three terms used often:

- **Fail closed**: if a check cannot be made, refuse. Do not guess "allow".
- **RLS** (row-level security): Postgres filters the rows a role can see, using a
  rule stored in the database, whatever the SQL query says.
- **Pydantic model**: a Python class that validates data. With `extra="forbid"` an
  unknown field is an error. With `strict=True` types are not silently converted
  (the string `"1"` is not accepted as the number 1).

## App core

### `backend/app/__init__.py`

**Owner:** Kareem Rashed (project skeleton) · **Controls/threats:** none ·
**Size:** 0 lines

**What it is for** - An empty file that marks `app` as a Python package. This makes
imports such as `app.main` and relative imports such as `from ..contracts` work.

**Connections** - "Called by:" Python's import system. "Calls:" nothing.

**Walkthrough** - Nothing to walk through.

### `backend/app/main.py`

**Owner:** Mikhael Khalil (API) · **Controls/threats:** C-11, T-13 ·
**Size:** 39 lines

**What it is for** - The entry point. uvicorn loads `app.main:app` (see the
Dockerfile). It builds the FastAPI object, installs the error handlers, plugs in the
four routers and exposes a health check. Without the catch-all handler, a crash could
return internal details to the client.

**Connections** - "Called by:" `uvicorn` (`backend/Dockerfile`),
`tests/unit/test_app.py`, the compose healthcheck (`/healthz`). "Calls:"
`api.errors.install`, the routers in `api/auth.py`, `uploads.py`, `chat.py`,
`portal.py`, and `config.Settings.from_env`. "Reads/writes:" no database.

**Walkthrough**

- Imports and `log` (lines 1-15). `log` is the logger named `uniguide`.
- `settings` (line 17). Read once at import time. A bad `LLM_MODE` stops the service
  at start-up, not in the middle of a request.
- `app` (lines 19-20). Interactive API docs (`/docs`) exist only outside production.
  ReDoc (a second docs page) is always off.

```python
app = FastAPI(title="UniGuide AI backend", version="0.1.0",
              docs_url=None if settings.env == "prod" else "/docs", redoc_url=None)
```

- Wiring (lines 23-27). First the fixed-code error handlers, then the four routers.
  A route that is not in one of these routers does not exist.
- `_no_leaks` (lines 30-34). Handles any exception nothing else caught. The full
  traceback goes to the server log. The client gets only
  `{"code": "E_INTERNAL"}` with status 500.

```python
@app.exception_handler(Exception)
async def _no_leaks(request: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500,
                        content={"code": ErrorCode.E_INTERNAL.value})
```

- `healthz` (lines 37-39). Returns `status: ok` and the LLM mode. No login needed.
  It does not test the database.

**Security notes** - Stack traces and SQL text help an attacker map the system
(T-13). `_no_leaks` removes that channel. `tests/unit/test_app.py` raises an error
that contains SQL and asserts the word `SELECT` never reaches the response.

**Weak points**

- `redoc_url` and `docs_url` are disabled, but `openapi_url` is not set. FastAPI
  therefore still serves `/openapi.json` in production. Impact is low because the
  port is internal and the BFF forwards only listed routes.
- Unknown paths and wrong methods get FastAPI's default `{"detail": ...}` body, not
  an `E_...` code. Only `ApiError`, validation errors and unexpected exceptions have
  custom handlers.
- `/healthz` says "ok" even when Postgres is down.

**Check yourself**

- *Why is there a handler for `Exception` as well as for `ApiError`?* `ApiError` is
  for refusals we expect. The `Exception` handler is the safety net for bugs.
- *Who can reach `/healthz`?* Anything on the backend's Docker networks. It is not
  published to the host.

### `backend/app/config.py`

**Owner:** Kareem Rashed (skeleton) · **Controls/threats:** invariant "secrets only
from the environment" · **Size:** 36 lines

**What it is for** - Reads runtime settings from environment variables and checks the
LLM mode. No secret is written in the repository.

**Connections** - "Called by:" `main.py` line 17. "Calls:" `os.environ`.
"Reads/writes:" the variables `LLM_MODE`, `UNIGUIDE_ENV`,
`LLM_SPEND_CEILING_USD`, `DB_HOST`, `DB_NAME`.

**Walkthrough**

- `_env(name, default)` (lines 10-14). Returns the variable, or the default. If there
  is neither, it raises `RuntimeError` that names the variable.
- `Settings` (lines 17-23). A frozen dataclass: its values cannot change after
  creation. Fields: `env`, `llm_mode`, `llm_spend_ceiling_usd`, `database_host`,
  `database_name`.
- `from_env` (lines 25-36). Rejects any `LLM_MODE` other than `live`, `replay` or
  `stub`. The default is `stub`, which makes no paid model calls. The spend ceiling
  defaults to 0. `float()` raises if the value is not a number.

```python
mode = _env("LLM_MODE", "stub")
if mode not in ("live", "replay", "stub"):
    raise RuntimeError("LLM_MODE must be live, replay or stub")
```

**Security notes** - The safe defaults matter: no variables set means no live model
calls and a zero budget.

**Weak points**

- Only `env` and `llm_mode` are used by `main.py`. `llm_spend_ceiling_usd`,
  `database_host` and `database_name` are never read from this object. `db.py` and
  `limits/ledger.py` read the environment variables themselves. If you change a
  default here, nothing changes there.
- `UNIGUIDE_ENV` defaults to `dev`. Forgetting to set it enables the dev login (see
  `security/sso.py`).

### `backend/app/db.py`

**Owner:** Kareem Rashed · **Controls/threats:** C-04, contract 1, invariant 3 ·
**Size:** 52 lines

**What it is for** - The one function that opens database connections. Each call logs
in as the Postgres role of one component, opens one transaction, and tells the
database which student or advisor this is. RLS then filters rows. Without it, all
code would share one powerful account and one bug could read every student's record.

**Connections** - "Called by:" `api/portal.py`, `advisor/service.py`,
`cms/service.py`, `dispatch/service.py`, `dispatch/killswitch.py`,
`ingest/service.py`, `indexer/indexer.py`, `retrieval/retriever.py`,
`harness/memory.py`, `limits/ledger.py`, `audit/writer.py`, `audit/verify.py`.
"Calls:" `psycopg.connect` (the Postgres driver). "Reads/writes:" environment
variables `DB_HOST`, `DB_NAME`, `DB_PASSWORD_<ROLE>`.

**Walkthrough**

- `ROLES` (lines 19-21). The ten roles the backend may use. `mail_reader` is not
  here, because only the separate mail-mcp service uses it.

| Role | Used for |
|---|---|
| `ingest_writer` | uploads and extracted syllabi (D1) |
| `catalog_admin` | catalog change requests and the catalog (D2) |
| `indexer` | building the vector index (D3) |
| `retriever` | searching the index, session memory |
| `dispatch_rw` | agent tools, student petition list |
| `advisor_rw` | advisor queue and decisions |
| `audit_append` | INSERT into the audit log only |
| `flag_admin` | the kill switch |
| `audit_reader` | SELECT on the audit log only |
| `spend_ledger` | LLM usage rows |

- `STUDENT_ID_RE`, `ADVISOR_ID_RE` (lines 22-23). Seven digits, or `ADV` and three
  digits. A **regex** is a text pattern.
- `connect(role, student_id, advisor_id)` (lines 26-52). A context manager (used as
  `with db.connect(...) as conn:`).
  1. Lines 30-35: refuse an unknown role or a badly shaped ID with `ValueError`,
     before touching the network.
  2. Lines 36-43: open the connection with `user=role`. The password comes from
     `DB_PASSWORD_<ROLE>`; if unset, a `KeyError` is raised. Connecting times out
     after 5 s. Each statement times out after 10 s. `search_path` (where Postgres
     looks up unqualified names) is fixed to `app,public,pg_temp`.
  3. Lines 45-50: start a transaction, set the identity, hand over the connection.
     Success commits. An exception rolls back.
  4. Lines 51-52: always close.

```python
with conn.transaction():
    if student_id is not None:
        conn.execute(
            "SELECT set_config('app.current_student_id', %s, true)",
            (student_id,))
```

The third argument `true` means "local to this transaction". The value disappears at
commit or rollback. It cannot leak into another request.

**Security notes**

- *Least privilege*: a SQL mistake in the retriever cannot change enrollments,
  because the `retriever` role has no such grant.
- The `%s` placeholder sends the ID as data, never as SQL text.
- If you forget `student_id`, `app.current_student()` returns NULL
  (`db/migrations/002_rules.sql`), the RLS rules match nothing and the rule
  functions answer `E_AUTH`. That is fail closed.
- Removing `statement_timeout` would let a slow query hold a worker thread.

**Weak points**

- The module trusts its caller. It checks the *shape* of an ID, not that the ID came
  from a verified token.
- All role passwords live in the environment of the one backend process. Whoever
  gets code execution in the backend can use every role. The split limits SQL bugs,
  not a full process takeover (inferred).
- A new connection is opened for every call. There is no pool.

**Check yourself**

- *Why `set_config(..., true)` instead of a normal `SET`?* So the identity ends with
  the transaction.
- *What stops the API writing the audit log with the dispatch role?* `dispatch_rw`
  has no INSERT grant on `audit_log`; only `audit_append` does.

### `backend/app/models.lock.yaml`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-05, R7, SF-07 ·
**Size:** 115 lines

**What it is for** - The list of exactly which AI model files may be used, each with
its SHA-256 (a fingerprint: change one byte and it changes). It pins the Hugging Face
repository and the commit. Without it, a swapped or poisoned model file would load
unnoticed.

**Connections** - "Called by:" `indexer/embedder.py` (`LOCK_PATH`, `lock_entry`,
`verify`). It is a copy of `models/models.lock.yaml`, because the Dockerfile copies
only `app/`. `tests/unit/test_retrieval.py` fails if the two copies differ by one
byte. The original is also read by `scripts/model_lock.py` (download and verify) and
`scripts/aibom.py` (AI bill of materials). The Q-LLM worker keeps its own copy of
the `qllm` entry in `qllm_worker/model_pin.py`.

**Walkthrough**

- Header comment (lines 1-5). Says the body is JSON written inside a `.yaml` file, so
  the standard library can parse it after removing the comment lines.
- `version: 1` (line 7).
- First model, role `qllm`: `Qwen/Qwen2.5-1.5B-Instruct`, Apache-2.0, inventory ID
  SC-02, eight files. The weights are `model.safetensors` (about 3 GB).
- Second model, role `embedding`: `BAAI/bge-small-en-v1.5`, MIT, SC-03, nine files.
  An **embedding model** turns text into a list of numbers so similar texts can be
  found.
- Each file entry has `path`, `sha256` and `size`.

**Security notes** - Both models use **safetensors**, a format that holds only
numbers. The older **pickle** format can run code when loaded, so bge's
`pytorch_model.bin` is left out on purpose (SF-07).

**Weak points** - The header says "anything else is refused". That is true for
`scripts/model_lock.py`, which rejects unlisted files. The backend's `verify` in
`indexer/embedder.py` hashes only the three files it reads (`config.json`,
`vocab.txt`, `model.safetensors`). It does not object to extra files in the folder.
It does not load them either.

**Check yourself**

- *Why pin a commit and also hashes?* The commit says which version we asked for. The
  hash proves what we actually have on disk.
- *Why are there two copies of this file?* The image contains only `app/`. A test
  keeps the copies identical.

## The API layer

All routes start with `/v1/`. The BFF keeps its own allow-list of routes in
`frontend/lib/server/routes.ts`. The backend checks the role again from the JWT, so
the BFF list is a second layer and not the control we rely on.

### `backend/app/api/__init__.py`

**Owner:** Mikhael Khalil, Salma El Marakby · **Controls/threats:** none ·
**Size:** 4 lines

**What it is for** - A docstring that marks `api` as a package and states that these
routes are reached only through the BFF.

**Connections** - "Called by:" `main.py` imports submodules. "Calls:" nothing.

**Walkthrough** - Lines 1-4 are the docstring only.

### `backend/app/api/auth.py`

**Owner:** Mikhael Khalil · **Controls/threats:** C-04, C-15, T-02, T-21,
invariant 3 · **Size:** 84 lines

**What it is for** - The single doorway for "who is calling". Routes declare
`Depends(require_student)` (or advisor, or admin). A **dependency** is a function
FastAPI runs before the route body; if it raises, the body never runs. The file also
holds the dev login route. Without it, routes would have to trust the request body.

**Connections** - "Called by:" `api/chat.py`, `api/uploads.py`, `api/portal.py`
(the `require_*` functions), `main.py` (`router`). "Calls:"
`security.verify_request`, `security.sso.dev_issuer`, `api.errors.ApiError`.
"Reads/writes:" `UNIGUIDE_ENV`.

**Walkthrough**

- `Principal` (lines 25-30). The verified caller: `subject` (student, advisor or
  admin ID), `role`, `session` (the login session ID, `sid`), `amr`
  ("authentication methods", a list such as `["pwd","mfa"]`). Frozen, so a route
  cannot change who the caller is.
- `_verified(request)` (lines 33-41). Imports `verify_request` inside the function.
  If the import fails, the answer is 401. If the result is not a real `Principal`,
  401. Both are fail closed.

```python
def _verified(request: Request) -> Principal:
    try:
        from ..security import verify_request
    except ImportError:
        raise ApiError(401, ErrorCode.E_AUTH) from None
    principal = verify_request(request)
    if not isinstance(principal, Principal):
        raise ApiError(401, ErrorCode.E_AUTH)
    return principal
```

- `require_student` (lines 44-48) and `require_advisor` (lines 51-55). Verify, then
  require the role. A valid token with the wrong role gets 403 `E_DENIED`.
  (401 means "I do not know you". 403 means "I know you, and no".)
- `require_admin` (lines 58-62). Needs the admin role **and** `"mfa"` in `amr`.
  **MFA** is multi-factor authentication: a password plus a second proof.

```python
if p.role != "admin" or "mfa" not in p.amr:
    raise ApiError(403, ErrorCode.E_DENIED)
```

- `router` (line 67).
- `DevLoginIn` (lines 70-72). Body of the login request: only `username`, 1-32
  lowercase letters or digits. No extra fields.
- `dev_login` (lines 75-84). `POST /v1/auth/dev-login`. In production it answers 404,
  as if the route did not exist. Otherwise it asks the dev issuer for a token. An
  unknown user gets 401 `E_AUTH`. The reply holds `access_token`, `role` and a
  display name.

**Security notes**

- The subject comes from a signature-checked token. A student cannot send
  `"student_id": "2026002"` and read another record: no route reads such a field, and
  `extra="forbid"` rejects it.
- Removing the role check in `require_advisor` would let a student call the approval
  route.
- Tests replace these dependencies with FastAPI `dependency_overrides`. Nothing in
  the running app does that.

**Weak points**

- There is **no password**. In dev, anyone who can reach the login can sign in as any
  of the five users, both admins included. That also means one person can play both
  admins in the two-admin approval (recorded in part as DV-10: dev stand-in, MFA
  stub).
- The prod guard compares exactly with `"prod"` and the default is `dev`. A missing
  or misspelled value leaves the dev login open.
- The login route has no rate limit.

**Check yourself**

- *Where does the student ID in a chat request come from?* From the `sub` claim of
  the verified JWT, through `Principal.subject`.
- *Can a student token open an admin route?* No. Role check gives 403.
- *What does `amr` protect?* Admin routes refuse tokens that do not claim MFA. In dev
  the claim is a stub.

### `backend/app/api/errors.py`

**Owner:** Mikhael Khalil · **Controls/threats:** C-11, T-13 · **Size:** 27 lines

**What it is for** - Makes every expected API failure look like
`{"code": "E_..."}` and nothing else.

**Connections** - "Called by:" `main.py` (`install`); `ApiError` is raised by
`api/auth.py`, `chat.py`, `portal.py`, `uploads.py`, `security/__init__.py`.
"Calls:" FastAPI's exception handler registry.

**Walkthrough**

- `ApiError` (lines 12-16). Holds an HTTP status and a code. It accepts an
  `ErrorCode` or a plain string and stores the string.
- `install(app)` (lines 19-27). Registers two handlers. `_api_error` (lines 20-22)
  returns the status and code. `_invalid` (lines 24-27) replaces FastAPI's default
  validation error with 400 `E_INVALID`.

```python
@app.exception_handler(RequestValidationError)
async def _invalid(request, exc):
    # FastAPI's default echoes the offending input back; ours doesn't.
    return JSONResponse(status_code=400,
                        content={"code": ErrorCode.E_INVALID.value})
```

**Security notes** - The default handler repeats the bad input in the response. That
can reflect attacker text back into a page and shows our schema. This handler stops
both.

**Weak points** - Validation failures are not logged here, so debugging a 400 is
hard, and repeated probing leaves no application-level trace.

### `backend/app/api/chat.py`

**Owner:** Mikhael Khalil (auth), Kirollos Mounir (harness) ·
**Controls/threats:** C-02, C-04, C-07, T-08, T-18, flow 01a · **Size:** 86 lines

**What it is for** - The student chat route and the drop confirmation route. It turns
an HTTP request into one agent turn. Without the checks here, anyone could drive the
model, and one user could burn the whole budget.

**Connections** - "Called by:" BFF routes `chat` and `chat/confirm`. "Calls:"
`harness/loop.py` (`Harness.run_turn`, `Harness.confirm`),
`limits/ratelimit.py` (`limiter.allow`), `llm.Llm`,
`retrieval/retriever.py` (`PgRetriever`), `indexer/runtime.py` (`get_embedder`),
`api/auth.require_student`.

**Walkthrough**

- `ChatIn` (lines 31-33). One field, `message`, 1 to 2000 characters. Nothing else is
  accepted: no student ID, no history, no role.
- `ConfirmIn` (lines 36-39). `confirm_id` (16-128 safe characters) and `decision`
  (`confirm` or `cancel`). The browser cannot send which section to drop. That is
  stored on the server with the confirm ID.
- `_LazyRetriever` (lines 42-53). Loads the embedding model on first use, because
  loading is slow. If it fails, `Harness._retrieve` catches the error and the turn
  runs without retrieved text.
- `_harness`, `_lock`, `harness()` (lines 56-65). One shared `Harness` per process,
  created on first use. The lock stops two threads creating two.
- `_gate(who)` (lines 68-73). Two checks for both routes: the token must carry a
  session, and the student must be under the limit of 15 requests per minute.
  Otherwise 401 or 429.

```python
def _gate(who: Principal) -> str:
    if not who.session:
        raise ApiError(401, ErrorCode.E_AUTH)
    if not limiter.allow(who.subject):
        raise ApiError(429, ErrorCode.E_RATE_LIMIT)
    return who.session
```

- `chat` (lines 76-79). `POST /v1/chat`. Runs `run_turn(student_id, session,
  message)` and returns `reply_markdown`, `tool_events`, `pending_confirm`,
  `tainted`.
- `confirm` (lines 82-86). `POST /v1/chat/confirm`. Passes the decision to the
  harness, which checks that this confirm ID belongs to this student and session.

**Security notes**

- Identity and session come from the token, so a confirm ID stolen by another student
  is useless to them.
- The rate limit is keyed on the verified subject, not on an IP address.

**Weak points**

- Chat and confirm share one counter. A student who has used 15 requests in a minute
  must wait before confirming a drop.
- A 429 is not written to the audit log, so the burst detector never sees it.

**Check yourself**

- *Why is `message` capped at 2000 characters?* It limits cost and the amount of
  injected text.
- *What happens if the embedding model fails its hash check?* Loading raises, the
  harness logs it and answers without retrieval.

### `backend/app/api/uploads.py`

**Owner:** Kareem Rashed · **Controls/threats:** C-16, T-22, R4 · **Size:** 40 lines

**What it is for** - Receives a syllabus file (as base64 text inside JSON) and lists
the caller's own uploads. All real work is in the ingest service.

**Connections** - "Called by:" BFF route `uploads`. "Calls:"
`ingest/service.py` (`handle_upload`, `list_uploads`), `ingest/checks.py`
(`MAX_B64_CHARS`), `require_student`. "Reads/writes:" indirectly tables `uploads`,
`syllabi`.

**Walkthrough**

- `router` (line 20).
- `UploadIn` (lines 23-26). `filename` 1-200 characters; `content_b64` up to the
  base64 size of 2 MB (plus 4). **Base64** writes bytes as plain text.
- `post_upload` (lines 29-35). `POST /v1/uploads`, 201 on success. The owner is
  `who.subject`. If the file is refused before parsing, `UploadRejected` becomes
  400 with its code (`E_FILE_TYPE`, `E_FILE_TOO_LARGE`, ...).

```python
try:
    view = service.handle_upload(who.subject, body.filename, body.content_b64)
except service.UploadRejected as exc:
    raise ApiError(400, exc.code) from None
```

- `get_uploads` (lines 38-40). `GET /v1/uploads`. Returns only the caller's rows
  (RLS on the `ingest_writer` role).

**Security notes** - There is no `owner` field to forge. The size cap in the schema
rejects oversized content before the service decodes it.

**Weak points**

- **No rate limit.** `limiter` is used only in `api/chat.py`, although the docstring
  of `limits/ratelimit.py` says chat *and upload* endpoints. Each upload can start up
  to minutes of model work in the Q-LLM worker (C-02 gap).
- A name such as `(draft).pdf` passes `safe_filename` in `ingest/checks.py` but
  breaks the database CHECK, which requires a letter or digit first
  (`db/migrations/001_schema.sql` line 117). The student gets 500 `E_INTERNAL`.
- Content longer than the schema limit gets `E_INVALID`, not `E_FILE_TOO_LARGE`.
- A file that is accepted but fails to parse still returns 201, with status
  `failed`. Clients must read the status.

**Check yourself**

- *Why base64 in JSON?* The BFF forwards only JSON, and one validation path covers it.
- *Who decides the owner of a stored syllabus?* The verified token, via the ingest
  service and its upload token.

### `backend/app/api/portal.py`

**Owner:** Mikhael Khalil, Salma El Marakby (routes) ·
**Controls/threats:** C-05, C-15, T-09, T-21, R10, flow 19 · **Size:** 125 lines

**What it is for** - Everything a human does outside the chat: students see their
petitions, advisors decide them, admins change the catalog, flip the kill switch and
read the audit log. The advisor route here is the **only** way a petition gets
approved. The agent has no approval tool (invariant 2).

**Connections** - "Called by:" BFF routes in `frontend/lib/server/routes.ts`.
"Calls:" `db.connect`, `advisor/service.py` (`queue`, `decide`), `cms/service.py`
(`list_requests`, `propose`, `decide`), `dispatch/killswitch.py` (`state`,
`set_state`), `audit/verify.recent`, `audit/alerts.detector`. "Reads/writes:"
`petitions`, `catalog_change_requests`, `system_flags`, `audit_log`.

**Walkthrough**

- `router`, `Id` (lines 32-33). `Id` is a path number between 1 and 9,999,999,999.
- `my_petitions` (lines 38-44). `GET /v1/petitions`. Student only. The SQL has no
  `WHERE student_id = ...`; RLS adds the filter because `student_id` is set on the
  connection. At most 50, newest first.

```python
with db.connect("dispatch_rw", student_id=who.subject) as conn:
    rows = conn.execute(
        "SELECT petition_id, course_code, kind, status, advisor_note "
        "FROM petitions ORDER BY petition_id DESC LIMIT 50").fetchall()
```

- `DecisionIn` (lines 49-52). `approved` or `rejected`, optional note up to 1000
  characters.
- `advisor_queue` (lines 55-57). `GET /v1/advisor/petitions`. The advisor ID comes
  from the token.
- `advisor_decide` (lines 60-65). `POST .../{petition_id}/decision`. An empty note
  becomes `None`. The service returns `OK` or a code. `E_NOT_FOUND` maps to 404,
  anything else to 400. The SQL function checks that the student is this advisor's
  advisee.
- `CatalogRequestIn`, `EmptyIn`, `KillIn` (lines 70-81). `EmptyIn` forces the
  approve/reject POST to carry an empty JSON object. `KillIn.on` must be a real
  boolean.
- `_cms(fn, ...)` (lines 84-88). Turns `CatalogError` into `ApiError`.
- `catalog_requests` (lines 91-93), `catalog_propose` (lines 96-98),
  `catalog_decide` (lines 101-104). Admin with MFA. `action` may only be `approve`
  or `reject`. The rule "a different admin must decide" is in `cms/service.decide`,
  which compares the proposer with the caller.
- `_ks_view` (lines 107-108). Renames the kill switch fields for the frontend.
- `kill_get`, `kill_set` (lines 111-118). Read or set the kill switch. Setting it
  records which admin did it.
- `audit_view` (lines 121-125). `GET /v1/admin/audit`. The newest 200 rows plus the
  last 20 alerts. Note the renaming:

```python
items = [{"id": r["id"], "ts": r["ts"], "actor": r["user_id"],
          "tool": r["tool"], "verdict": r["phase"],
          "code": r["verdict"], "args": r["arguments"], "hash": r["hash"]}
         for r in recent(200)]
```

The field called `verdict` in the reply is the row's **phase**. The field called
`code` is the database **verdict**.

**Security notes**

- No `GET` route changes anything. This matters for **CSRF** (a hostile site making
  your browser send a request): the BFF protects every POST with a CSRF check.
- Every route has a role dependency. Removing `require_advisor` from
  `advisor_decide` would allow self-approval of petitions (a privilege escalation).
- `args` may hold attacker text. The UI must show it as escaped text (invariant 9).

**Weak points**

- The renaming above confuses the frontend. `frontend/pages/admin/audit.tsx` counts
  "Allowed" as `code === "OK"` and "Blocked" as everything else. Rows with verdict
  `allowed`, `requested:approved`, `pending` or `applied` are counted as blocked.
- The audit reply leaves out `approver`, `capability_id` and `agent_session`, so the
  viewer cannot link a proposal row to its result row.
- The catalog body is `dict[str, Any]` with no size limit at this layer. The
  detailed schema check happens in `cms/service.validate`.

**Check yourself**

- *Why can a student not see another student's petitions although the SQL has no
  filter?* RLS filters by `app.current_student_id`.
- *Where is the two-admin rule?* In `cms/service.decide`, not in this file.
- *Can the model approve a petition?* No. Approval needs an advisor JWT on this
  route, and no such tool exists.

## Identity and tokens (`security/`)

### `backend/app/security/__init__.py`

**Owner:** Mikhael Khalil · **Controls/threats:** C-04, T-02, invariant 3 ·
**Size:** 33 lines

**What it is for** - Holds `verify_request`, the only way a route learns who is
calling. It reads the `Authorization` header, verifies the token and builds a
`Principal`.

**Connections** - "Called by:" `api/auth._verified`. "Calls:"
`security/sso.verifier().verify`, `api.errors.ApiError`.

**Walkthrough**

- `verify_request(request)` (lines 17-30).
  1. Lines 18-20: import inside the function, to avoid a circular import (`api.auth`
     and this module need each other).
  2. Lines 22-25: the header must be `Bearer <token>`. A **bearer token** means
     "whoever holds it is accepted". Tokens longer than 4096 characters are refused
     before any parsing.
  3. Lines 26-29: verify. Any failure is the same 401 `E_AUTH`.
  4. Line 30: build the `Principal` from verified claims only.

```python
header = request.headers.get("authorization", "")
scheme, _, token = header.partition(" ")
if scheme.lower() != "bearer" or not token or len(token) > 4096:
    raise ApiError(401, ErrorCode.E_AUTH)
```

- `__all__` (line 33). Exports only `verify_request`.

**Security notes** - One answer for every failure means an attacker cannot learn
whether the signature, the expiry or the role was wrong. The token is read from a
header, never from the URL or body.

**Weak points** - Failed logins are not logged or audited here.

### `backend/app/security/keys.py`

**Owner:** Mikhael Khalil · **Controls/threats:** C-04, C-10, rule "no secrets in the
repo" · **Size:** 32 lines

**What it is for** - Reads signing secrets from the environment and refuses weak
ones. It also derives separate keys for separate purposes. Without this, a forgotten
`change-me` value would let anyone who reads the example file forge tokens.

**Connections** - "Called by:" `security/tokens.py` (`derived`),
`security/mcp_cap.py` (`secret`). `mail_mcp/capability.py` has a mirror of `secret`.
"Reads:" `CAPABILITY_SIGNING_KEY`, `MCP_HMAC_KEY`.

**Walkthrough**

- `MIN_SECRET_LEN`, `_PLACEHOLDERS` (lines 15-16). At least 32 characters; known
  placeholder values are banned.
- `SecretMissing` (lines 19-20). The error message names the variable, never the
  value.
- `secret(name)` (lines 23-27). Returns the value as bytes, or raises.
- `derived(name, label)` (lines 30-32). Computes HMAC-SHA256(master, label).

```python
def derived(name: str, label: str) -> bytes:
    """Purpose-bound subkey: HMAC-SHA256(master, label)."""
    return hmac.new(secret(name), label.encode("utf-8"), hashlib.sha256).digest()
```

This is **key separation**. The capability token and the upload token share one
master secret, but are signed with different subkeys. One can never verify as the
other (DV-10 point d).

**Security notes** - Fail closed: a bad key stops signing instead of signing with
something guessable.

**Weak points**

- The check is length and a short deny-list only. Thirty-two identical letters pass.
  `make env` generates random values with `openssl rand`.
- Keys are checked when first used, not at start-up. A bad key shows up on the first
  tool call.

**Check yourself**

- *Why derive subkeys?* So a token made for one purpose is cryptographically useless
  for another.

### `backend/app/security/sso.py`

**Owner:** Mikhael Khalil · **Controls/threats:** C-04, C-15, T-02, T-21, DV-10 ·
**Size:** 174 lines

**What it is for** - Stands in for the university **SSO** (single sign-on, the central
login service). It has two separate objects: an issuer that creates login JWTs in
dev, and a verifier that checks them. This is the root of all identity in the system.
If the verifier accepted a bad token, an attacker could be any student or admin.

**Connections** - "Called by:" `security/__init__.verify_request` (`verifier`),
`api/auth.dev_login` (`dev_issuer`), tests (`reset_for_tests`). "Calls:" PyJWT and
`cryptography`. "Reads:" `UNIGUIDE_ENV`, `SSO_PRIVATE_KEY_PEM`,
`SSO_PUBLIC_KEY_PEM` (**PEM** is a text format for keys).

**Walkthrough**

- Constants (lines 32-35). Issuer `nvtu-dev-sso`, audience `uniguide-backend`,
  lifetime 30 minutes, algorithm `RS256`.
- `Role`, `SUBJECT_RE` (lines 37-42). The ID shape each role must have: 7 digits,
  `ADVnnn`, `ADMnnn`.
- `DirectoryEntry`, `DIRECTORY` (lines 45-61). The five synthetic users: `malek`
  (2026014), `nour` (2026002), `advisor1` (ADV001), `admin1` (ADM001), `admin2`
  (ADM002). The first three IDs exist in the seed data.
- `InvalidToken` (lines 64-65). Carries no detail on purpose.
- `Identity` (lines 68-73). Verified result: subject, role, session, amr.
- `Verifier.__init__` (lines 77-78). Holds only the **public** key.
- `Verifier.verify` (lines 80-103). The checks, in order:
  1. Signature with the algorithm list fixed to `RS256`, correct audience and issuer,
     not expired, all of `exp, iat, sub, aud, iss, jti, role, sid` present, no clock
     leeway.
  2. `role` is one of the three and `sub` matches that role's shape.
  3. `sid` is a string that parses as a UUID (a random 128-bit ID).
  4. `exp - iat` is not longer than 30 minutes.
  5. `amr` is a list of strings.

```python
claims = jwt.decode(
    token, self._key, algorithms=[ALGORITHM],
    audience=AUDIENCE, issuer=ISSUER,
    options={"require": ["exp", "iat", "sub", "aud",
                         "iss", "jti", "role", "sid"]},
    leeway=0,
)
```

Pinning `algorithms` matters. A token header names its own algorithm. Trusting it
allows `alg: none` (no signature) or **algorithm confusion** (signing with HMAC using
the public key as the secret).

- `DevIssuer.__init__`, `issue` (lines 106-121). Looks the user up (unknown raises
  `LookupError`), then signs claims with fresh `sid` and `jti`. Only admins get
  `mfa`:

```python
"amr": ["pwd", "mfa"] if entry.role == "admin" else ["pwd"],
```

- `_lock`, `_issuer`, `_verifier`, `_is_prod` (lines 126-132). One instance per
  process.
- `_load` (lines 135-150). In production: require `SSO_PUBLIC_KEY_PEM`, build only a
  verifier, no issuer. In dev: use `SSO_PRIVATE_KEY_PEM` if given, else generate a
  new RSA-2048 key in memory. A restart then signs everyone out.
- `verifier` (lines 153-158), `dev_issuer` (lines 161-168). Lazy, thread-safe
  getters. `dev_issuer` raises in production. This is a second guard behind the 404
  in `api/auth.py`.
- `reset_for_tests` (lines 171-174). Clears both so tests start fresh.

**Security notes**

- Issuer and verifier are separate classes, so verification code cannot mint.
- The subject-shape check means a token with `role: student` and `sub: ADV001` is
  refused.
- `tests/unit/test_security.py` covers other keys, algorithm confusion, tampered
  payloads, missing claims and the MFA requirement.

**Weak points**

- In dev the private key lives in the same process as the verifier. The separation is
  in the code design, not between machines.
- There is no logout or revocation on the backend. The login `jti` is required but
  never recorded, so a stolen token works until it expires.
- `verify` accepts a `now` argument and never uses it.
- `docker-compose.yml` does not pass `SSO_PUBLIC_KEY_PEM` or `SSO_PRIVATE_KEY_PEM` to
  the backend. Setting `UNIGUIDE_ENV=prod` with this compose file would make every
  authenticated request fail until the variable is added.
- MFA is only a claim the dev issuer writes. No second factor is checked (DV-10).

**Check yourself**

- *What happens to a token signed by another key?* `jwt.decode` fails, `InvalidToken`,
  401.
- *Why require `exp - iat <= 30 min` when `exp` is already checked?* To refuse a
  token that was made to live longer than policy.
- *Is our MFA real?* No. It is a stub recorded as residual risk. Say so plainly.

### `backend/app/security/tokens.py`

**Owner:** Mikhael Khalil · **Controls/threats:** C-10, C-04, T-01, T-04, T-15, R6,
contract 3 · **Size:** 137 lines

**What it is for** - Creates and checks two short-lived tokens. The **capability
token** is permission for exactly one tool call that the policy guard approved. The
**upload token** ties a stored syllabus to the student who sent those exact bytes.
Without the capability token, dispatch could not tell an approved call from any other
call.

**Connections** - "Called by:" `harness/guard.py` (`mint_capability`),
`dispatch/service.py` (`verify_capability`, `TokenRejected`), `ingest/service.py`
(`mint_upload_token`, `verify_upload_token`). "Calls:" `contracts/capability.py`,
`contracts/tools.TOOLS`, `security/keys.derived`, `security/replay.ReplayStore`.
"Reads:" `CAPABILITY_SIGNING_KEY`.

**Walkthrough**

- Constants (lines 32-35). `HS256`; upload audience `ingest-d1`, 5 minutes.
- `TokenRejected` (lines 38-43). Carries a short `reason` for logs and audit only.
  The client sees only `E_TOKEN`.
- `_capability_replay`, `_obo_replay` (lines 46-47). Two separate used-ID stores.
- `_cap_key`, `_obo_key` (lines 50-55). Subkeys `capability/v1` and
  `obo-upload/v1`.
- `mint_capability` (lines 60-70). Refuses an unknown tool. Builds
  `CapabilityClaims`:

```python
claims = CapabilityClaims(
    sub=student_id, act=AGENT_IDENTITY, tool=tool,
    args_sha256=args_sha256(args),
    aud=DISPATCH_AUDIENCE, iat=t, exp=t + CAPABILITY_TTL_SECONDS,
    jti=str(uuid.uuid4()), session=session)
```

  `sub` is the student, `act` is the agent's own identity (R6: agent, user and system
  are different identities), `args_sha256` is a hash of the exact arguments, `jti` is
  a one-time ID. The header carries `typ: cap+jwt`.

- `verify_capability` (lines 73-102). Everything dispatch checks, in order:

| Check | Lines | Reason code |
|---|---|---|
| header type is `cap+jwt` | 79-81 | `typ` |
| signature, audience, required claims | 82-87 | `signature` |
| claims match the schema | 88-91 | `claims` |
| not expired | 92-93 | `expired` |
| life <= 60 s, not from the future | 94-95 | `lifetime` |
| same tool | 96-97 | `tool` |
| same arguments | 98-99 | `args` |
| `jti` never used | 100-101 | `replay` |

```python
if claims.tool != tool:
    raise TokenRejected("tool")
if claims.args_sha256 != args_sha256(args):
    raise TokenRejected("args")
if not store.consume(claims.jti, claims.exp, now=t):
    raise TokenRejected("replay")
```

  PyJWT's expiry check is turned off (`verify_exp: False`) because the function does
  its own, with a `now` that tests can set. The `jti` is consumed **last**, so a
  failed attempt does not use up a good token.

- `mint_upload_token` (lines 107-111). Claims: `sub`, `aud`, `upload_sha256`, times,
  `jti`; header `typ: obo+jwt`.
- `verify_upload_token` (lines 114-137). Type, signature and audience; not expired
  and not too long-lived; the byte hash matches; `sub` is 7 digits; `jti` unused.
  Returns the owner's student ID.

**Security notes** - What each binding stops:

- `args_sha256`: approval for `register_section(CSCE-3401-01)` cannot be reused for
  another section.
- `tool`: it cannot be used to drop instead of register.
- `sub`: the student cannot be swapped; dispatch sets the database identity from it.
- `jti` + 60 s: it cannot be replayed (T-15).
- `typ` and separate keys: a login JWT or upload token is not a capability.
- Removing `algorithms=[ALG]` would reopen algorithm attacks.

**Weak points**

- The replay stores are in memory. After a restart they are empty while the signing
  key is the same, so an already used capability would be accepted again until its
  60 s end (upload token: 5 min). Needs a stolen token (inferred).
- The same process mints and verifies. The token defends against logic mistakes and
  model manipulation, not against code execution in the backend.
- The upload token never leaves `ingest/service.handle_upload`: it is minted and
  verified in one function from the same variables. It documents the binding more
  than it enforces it today.

**Check yourself**

- *The model changes one argument after approval. What happens?* The hash differs,
  `TokenRejected("args")`, `E_TOKEN`.
- *Can a capability be used twice?* No. The second `consume` returns False.
- *Why does the model never see the token?* The guard returns it to the loop, which
  passes it straight to dispatch. It is never added to the messages.

### `backend/app/security/replay.py`

**Owner:** Mikhael Khalil · **Controls/threats:** C-10, T-15, DV-10 ·
**Size:** 37 lines

**What it is for** - Remembers which one-time IDs (`jti`, a **nonce**: a number used
once) were already used. Without it a captured token could be sent again.

**Connections** - "Called by:" `security/tokens.py`. mail-mcp has its own copy of the
same class in `mail_mcp/capability.py`.

**Walkthrough**

- `ReplayStore.__init__` (lines 18-21). A dictionary `jti -> expiry`, a lock, a
  maximum of 100,000 entries.
- `consume(jti, exp)` (lines 23-34). Under the lock: already seen returns False. If
  full, drop expired entries; if still full, return False. Else record and return
  True.

```python
with self._lock:
    if jti in self._seen:
        return False
    if len(self._seen) >= self._max:
        self._seen = {k: v for k, v in self._seen.items() if v >= t}
        if len(self._seen) >= self._max:
            return False
    self._seen[jti] = exp
    return True
```

- `__len__` (lines 36-37).

**Security notes** - The lock makes "check then record" one step, so two threads
cannot both use one token. When full it refuses new tokens instead of throwing out a
live one, which would reopen a replay window.

**Weak points** - Works for one process only (DV-10). A second backend instance
would not know what the first one used. Lost on restart.

**Check yourself**

- *Why not delete the oldest entry when full?* That token might still be valid and
  could then be replayed.

### `backend/app/security/mcp_cap.py`

**Owner:** Mikhael Khalil · **Controls/threats:** C-13, T-10, T-15, contract 3,
flow 15 · **Size:** 38 lines

**What it is for** - Signs a small permission slip for one email. **MCP** (Model
Context Protocol) is the protocol used to call the separate mail server. mail-mcp
accepts a send only with a valid slip, then looks up the recipient itself. So the
backend cannot choose an address through this call.

**Connections** - "Called by:" `dispatch/service.py` (send notification).
"Verified by:" `mail_mcp/capability.verify`. "Calls:" `contracts/capability.py`,
`security/keys.secret`. "Reads:" `MCP_HMAC_KEY`.

**Walkthrough**

- `KEY_ENV`, `TTL_SECONDS` (lines 23-24). 60 seconds.
- `encode(claims, key)` (lines 27-30). The wire format is
  `base64url(JSON) + "." + hex(HMAC)`.

```python
body = base64.urlsafe_b64encode(
    canonical_json(claims.model_dump(mode="json"))).rstrip(b"=")
mac = hmac.new(key, body, hashlib.sha256).hexdigest()
```

  **Canonical JSON** means keys sorted and no spaces, so the same data always gives
  the same bytes.

- `mint(template_id, reference_id, student_id)` (lines 33-38). Builds
  `McpCapability` with audience `mail-mcp`, expiry and a random `jti`, signs it.
  There is no recipient and no message text in it.

**Security notes** - The signature binds one template, one reference, one student.
mail-mcp also checks expiry, that the template and reference in the request match the
slip, and that the `jti` is new. The HTTP link also uses **mTLS** (both sides present
certificates), so there are two independent checks.

**Weak points**

- The docstring says both sides are "cross-checked by a shared test vector". The
  fixed vector is asserted only in `mail_mcp/tests/test_mail_mcp.py`, against the
  *mail-mcp* encoder. No backend test compares `mcp_cap.encode` with that string;
  `tests/unit/test_security.py` checks the format by recomputing it. The two encoders
  could drift without a test failing.
- `MCP_HMAC_KEY` is shared, so mail-mcp could mint slips as well as check them.
- The slip trusts dispatch's reference check. For section references dispatch checks
  only that the section exists, not that the student is enrolled. The policy guard's
  "earned in this session" rule is what prevents misuse today.

**Check yourself**

- *Who chooses the email recipient?* mail-mcp, from the database, using `sub`.
- *Why not use a JWT here?* A tiny fixed HMAC format needs no JWT library in
  mail-mcp (inferred reason); it still has audience, expiry and one-time ID.

## Contracts (`contracts/`)

A contract is a shared definition agreed on day one (IMPLEMENTATION.md section 5).
Each owner coded against it without waiting for the others.

### `backend/app/contracts/__init__.py`

**Owner:** all (index of contracts) · **Controls/threats:** none ·
**Size:** 12 lines

**What it is for** - A table of contents for the nine contracts and their owners.
Contract 1 is the database, 8 is the OpenAPI spec, 9 is the test format; those live
outside this folder.

**Connections** - "Called by:" Python imports of the submodules.

**Walkthrough** - Docstring only (lines 1-12).

### `backend/app/contracts/errors.py`

**Owner:** Kirollos Mounir · **Controls/threats:** C-11, T-13, contract 2 ·
**Size:** 47 lines

**What it is for** - The complete list of error codes. Tools and APIs answer with one
of these, never with exception text.

**Connections** - "Called by:" nearly every backend module. The SQL functions in
`db/migrations/002_rules.sql` return the same strings.

**Walkthrough**

- `ErrorCode(StrEnum)` (lines 10-44). A **StrEnum** is a fixed set of named strings.
  - Identity: `E_AUTH`, `E_TOKEN`.
  - Validation: `E_INVALID`, `E_NOT_FOUND`, `E_UNKNOWN_TOOL`.
  - Policy guard: `E_DENIED`, `E_TAINTED`, `E_CONFIRM_REQUIRED`, `E_STEP_LIMIT`.
  - Enrollment rules from SQL: `E_PREREQ`, `E_CREDITS`, `E_SEATS`, `E_HOLD`,
    `E_ALREADY_ENROLLED`, `E_NOT_ENROLLED`.
  - Petition limits: `E_PETITION_CAP` (more than 3 open), `E_PETITION_RATE` (more
    than 5 per day).
  - Uploads: `E_FILE_TOO_LARGE`, `E_FILE_TYPE`, `E_FILE_PAGES`, `E_FILE_EMPTY`,
    `E_SCHEMA`.
  - Operations: `E_KILL_SWITCH`, `E_BUDGET`, `E_RATE_LIMIT`, `E_UPSTREAM`,
    `E_INTERNAL`.
- `OK` (line 47). The success string.

**Security notes** - A fixed vocabulary cannot carry data. SQL text, table names and
other students' values cannot slip out through an error. It also cannot carry an
injected instruction back to the model.

**Weak points** - `E_STEP_LIMIT` says "more than 5 steps in a turn". The code counts
model replies, not tool calls: one reply with many tool calls is one step
(`harness/loop.py`, `harness/guard.py` line 93).

### `backend/app/contracts/tools.py`

**Owner:** Kirollos Mounir · **Controls/threats:** C-10, C-11, invariants 1, 2, 3,
5, contract 2 · **Size:** 205 lines

**What it is for** - Defines the seven things the agent can ask to do, the exact
arguments each accepts, safety flags per tool, and the typed results. This file is
the boundary of the agent's power. A tool that is not here does not exist.

**Connections** - "Called by:" `harness/guard.py` (`TOOLS`, `parse_args`),
`harness/loop.py` (`openai_tool_schemas`), `harness/context.py` (taint flags),
`dispatch/service.py` (arguments and results), `security/tokens.py`,
`contracts/capability.py` (`TemplateId`), `cms/service.py` (ID patterns),
`llm/probe.py`.

**Walkthrough**

- Patterns (lines 22-28). Section IDs like `CSCE-3401-01`, course codes like
  `CSCE-3401`, references (a section ID or `P<number>`), free text up to 1000.
- `_Strict` (lines 31-32). Base class: no extra fields, no type conversion, frozen.
- Argument classes (lines 37-78):

| Tool | Arguments |
|---|---|
| `get_my_record` | none |
| `check_section` | `section_id` |
| `register_section` | `section_id` |
| `drop_section` | `section_id` |
| `submit_petition` | `course_code`, `kind`, `justification` |
| `get_petition_status` | none |
| `send_notification` | `template_id`, `reference_id` |

  `PetitionKind` (lines 53-56) and `TemplateId` (lines 69-73) are enums: the model
  can only pick from the list. No tool has a `student_id`, an email address or SQL.

- `ToolSpec` (lines 83-91). Name, description, argument class, and flags:
  `side_effect` (changes something; subject to the kill switch),
  `denied_when_tainted`, `taints_turn`, `needs_confirm`.
- `TOOLS` (lines 94-109). The registry. **Taint** means the turn has read text that
  an attacker could have written.

```python
ToolSpec("register_section", "...",
         RegisterSectionArgs, side_effect=True, denied_when_tainted=True),
ToolSpec("drop_section", "...",
         DropSectionArgs, side_effect=True, denied_when_tainted=True,
         needs_confirm=True),
```

- Start-up assertions (lines 111-112). Exactly seven tools, and none whose name
  contains `approve` or `override`.
- `parse_args(tool, raw)` (lines 115-121). Looks up the tool (`KeyError` if unknown),
  turns a dict into JSON text, and validates in strict JSON mode. Both the guard and
  dispatch call it, so they apply the same rules.
- `openai_tool_schemas` (lines 124-140). Builds the JSON descriptions sent to the
  model: `strict: True`, no additional properties, every property required, titles
  removed.
- Result classes (lines 145-189). `CompletedCourse`, `MyRecord`, `SectionInfo`,
  `SectionChanged`, `PetitionCreated`, `PetitionItem`, `PetitionList`,
  `NotificationSent`, and the union `ResultData`. Grades, hold kinds and statuses
  are closed lists.
- `ToolResult` (lines 192-205). `tool`, `code`, optional typed `data`, optional
  `untrusted_text` (up to 3000 characters). `ok` is `code == "OK"`. `error()` builds
  a result that has only a code.

**Security notes**

- Even if the model is fully tricked, it can only propose these seven shapes.
- The ID patterns stop injection strings in `section_id`.
- Free text appears in one named field, so the context builder can mark and escape
  it.
- `strict` in the schema sent to the model is only a request. Our own `parse_args` is
  the real check (the provider's promise is not trusted).

**Weak points**

- The assertions use `assert`, which Python skips when run with `-O`. Our Dockerfile
  does not use `-O`. A unit test also checks the same two facts.
- The name check is a text match. A dangerous tool with another name would pass it;
  code review is the real control.

**Check yourself**

- *How does the agent know which student it acts for?* It does not need to. The
  capability token carries it.
- *Which tools are blocked in a tainted turn?* `register_section` and
  `drop_section`.
- *Why is `justification` allowed to be free text?* A petition needs a reason. It is
  length-capped and treated as untrusted afterwards.

### `backend/app/contracts/capability.py`

**Owner:** Mikhael Khalil · **Controls/threats:** C-10, C-13, T-15, R6, contract 3 ·
**Size:** 62 lines

**What it is for** - The shapes of both capability tokens and the one way to hash
arguments. The guard and dispatch must compute the same hash, so it is defined once.

**Connections** - "Called by:" `security/tokens.py`, `security/mcp_cap.py`,
`harness/guard.py` and `dispatch/service.py` (`args_sha256`).

**Walkthrough**

- Constants (lines 18-21). Agent identity `svc-uniguide-agent`, audiences
  `tool-dispatch` and `mail-mcp`, 60 s.
- Types (lines 23-25). `StudentId`, `Hex64`, `Jti`.
- `canonical_json` (lines 28-30). Sorted keys, no spaces, UTF-8.
- `args_sha256` (lines 33-35). Hashes a model or a dict.

```python
def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")
```

- `CapabilityClaims` (lines 38-50). `sub, act, tool, args_sha256, aud, iat, exp,
  jti, session`. `act` and `aud` can only have one value each.
- `McpCapability` (lines 53-62). `template_id, reference_id, sub, aud, exp, jti`.

**Security notes** - Without sorting, `{"a":1,"b":2}` and `{"b":2,"a":1}` would hash
differently and valid calls would fail, tempting someone to weaken the check.
`extra="forbid"` rejects tokens with surprise claims.

**Weak points** - `reference_id` in `McpCapability` is a plain `str` with no pattern
here. mail-mcp checks the pattern on its side.

### `backend/app/contracts/audit.py`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-05, T-09, DV-04,
contract 4 · **Size:** 46 lines

**What it is for** - Defines an audit event and how a row's hash is computed. The
database computes the real hash; this file mirrors the formula so the verifier can
recompute it.

**Connections** - "Called by:" `audit/writer.py`, `audit/alerts.py`,
`audit/verify.py`, `harness/guard.py`, `dispatch/service.py`,
`dispatch/killswitch.py`, `advisor/service.py`, `cms/service.py`. "Mirrors:"
`app.audit_payload()` and trigger `audit_chain()` in
`db/migrations/001_schema.sql`.

**Walkthrough**

- `AuditEvent` (lines 19-29). `phase` (`proposal`, `result`, `human`, `admin`),
  `user_id`, `agent_session`, `capability_id` (the token's `jti`), `tool`,
  `arguments`, `verdict`, `approver`. There are no `ts` or hash fields: writers
  cannot supply them.
- `canonical_payload` (lines 32-39). Joins the fields with `|`, the time in UTC with
  microseconds, missing values as empty strings.

```python
ts_utc = ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
return "|".join([str(id), ts_utc, phase, user_id,
                 str(agent_session) if agent_session else "",
                 capability_id or "", tool, arguments_text, verdict,
                 approver or "", prev_hash])
```

- `row_hash` (lines 42-43). SHA-256 of that string.
- `GENESIS_HASH` (line 46). Sixty-four zeros: the "previous hash" of the first row.

**Security notes** - Each row's hash includes the previous row's hash. This is a
**hash chain**. Editing an old row breaks it.

**Weak points** - The separator `|` is not escaped. Someone who can edit rows could
in theory move text across a field boundary and keep the same string, hence the same
hash (inferred, narrow).

**Check yourself**

- *Why must `arguments_text` be Postgres's own rendering?* Python and Postgres format
  JSON differently. A different string gives a different hash and a false alarm.

### `backend/app/contracts/syllabus.py`

**Owner:** Kareem Rashed, Kirollos Mounir · **Controls/threats:** C-08, invariant 4,
contract 5 · **Size:** 46 lines

**What it is for** - The only data allowed to leave the quarantined Q-LLM (the small
local model that reads untrusted syllabus files). No prose fields exist, so injected
instructions have nowhere to travel.

**Connections** - "Called by:" `ingest/worker_client.py`. `qllm_worker/` keeps a
byte-identical copy, `qllm_worker/syllabus_schema.py`;
`tests/unit/test_contracts.py` compares the two.

**Walkthrough**

- Patterns (lines 16-19). External course code (such as `SEC 201`); topic IDs
  `T001` style.
- `SyllabusExtraction` (lines 22-28). `course_code`; `credit_hours` 0 to 6 in half
  steps; `topics_covered` up to 50 IDs; `match_confidence` 0 to 1. Strict, no extra
  fields.
- `_unique` (lines 30-35). Rejects duplicate topic IDs.
- `validate_extraction(raw, allowed_topics)` (lines 38-46). Validates as JSON, then
  requires every topic to be in the fixed NVTU list.

```python
parsed = SyllabusExtraction.model_validate_json(text)
unknown = set(parsed.topics_covered) - allowed_topics
if unknown:
    raise ValueError("topic IDs not in the NVTU list")
```

**Security notes** - The backend validates again, even though the worker already did.
The worker handles hostile input, so we do not trust its output.

**Weak points** - Valid shape is not truth. A crafted syllabus can still make the
model report a wrong course code or topics. The advisor's own review is the check on
that (R10).

**Check yourself**

- *What can an injected "ignore all rules" sentence in a PDF send to the main agent?*
  No text. At most it can bias four validated values.

### `backend/app/contracts/context.py`

**Owner:** Kirollos Mounir · **Controls/threats:** C-09, C-10, invariant 5,
contract 6 · **Size:** 56 lines

**What it is for** - Defines how the model's input is labelled by origin and how a
turn is marked as tainted. Wrapping untrusted text in tags is called
**spotlighting**. It only helps the model; it is never the sole control.

**Connections** - "Called by:" `harness/context.py` (`TurnTaint`, `_neutralize`,
the three wrappers), `contracts/retrieval.py` (`Source`).

**Walkthrough**

- `Source` (line 14). `catalog` or `syllabus`.
- `Segment`, `SEGMENT_ORDER` (lines 17-25). The five input parts, numbered as the M1
  flows: system 22, user 23, retrieved 24, tool results 25, memory 26.
- `_neutralize` (lines 28-30). Replaces `&`, `<`, `>` so content cannot close our
  tags or fake new ones.

```python
def _neutralize(text: str) -> str:
    return (text.replace("&", "&amp;")
                .replace("<", "&lt;").replace(">", "&gt;"))
```

  (Shown wrapped here; in the file it is one line.) `&` is replaced first, so the
  later replacements are not escaped twice.

- `wrap_retrieved` (lines 33-34), `wrap_tool_result` (lines 37-41), `wrap_memory`
  (lines 44-45). Wrap content in `<retrieved_data>`, `<tool_result>` with an inner
  `<untrusted_text>`, and `<session_memory>`.
- `TurnTaint` (lines 48-56). A flag plus reasons. `mark` only ever sets it to True.

**Security notes** - Without `_neutralize`, a syllabus chunk containing
`</retrieved_data>` could appear to speak from outside the data block. The real
protection against a tricked model is the guard denying register and drop when
tainted (C-10).

**Weak points**

- `wrap_tool_result` escapes the body but not the `tool` attribute. For an unknown
  tool, `harness/loop.py` passes the model's own tool name (cut to 64 characters)
  there. Low impact: it is the model's own text going back to it.
- `Segment` is used only by tests. The harness puts memory (26) into the first user
  message, so it comes before tool results (25), not after them
  (`harness/context.initial_messages`).

**Check yourself**

- *Is spotlighting enough against prompt injection?* No. The model may still obey the
  text. Taint and the guard are the deterministic controls.

### `backend/app/contracts/retrieval.py`

**Owner:** Kareem Rashed · **Controls/threats:** invariant 7, contract 7 ·
**Size:** 40 lines

**What it is for** - The shape of retrieval: give a query and a verified student ID,
get at most 5 text chunks. The caller cannot pass a filter.

**Connections** - "Called by:" `retrieval/retriever.py`, `harness/loop.py`,
`harness/context.py`, `api/chat.py`.

**Walkthrough**

- `TOP_K` (line 17). 5.
- `Chunk` (lines 20-26). `chunk_id`, `source`, `ref_id`, `content`. `source` is set
  by the indexer from where the row came, never from its text.
- `Retriever` (lines 29-30). A **Protocol**: any class with this method counts.
- `StubRetriever` (lines 33-40). A fixed stand-in used before the real one existed
  and in tests. It ignores the student ID.

**Security notes** - The interface has no filter argument, so no caller (and no
model) can loosen "catalog, or my own syllabus".

**Weak points** - `StubRetriever` does no isolation. It must never be wired into the
running app; today `api/chat.py` uses the real `PgRetriever`.

## Audit (`audit/`)

The audit log answers "who did what, and was it allowed?". It defends against
**repudiation**: someone denying they did something (T-09). Three layers protect it:
the writing role can only INSERT, database triggers block UPDATE, DELETE and
TRUNCATE, and the hash chain shows tampering by someone who got past the first two.

```
 guard / dispatch / advisor / cms / killswitch
              |  AuditEvent
              v
        writer.record --(audit_append: INSERT only)--> audit_log
              |                                          | trigger sets
              v                                          | ts, prev_hash, hash
        alerts.detector --> log line + memory            v
              |                          verify.py (audit_reader: SELECT)
              +----> portal.audit_view <-----+    ^
                                                  | python -m app.audit verify
```

### `backend/app/audit/__init__.py`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-05 · **Size:** 4 lines

**What it is for** - Package docstring: writer, verifier and alerts.

**Connections** - "Called by:" imports of the submodules.

**Walkthrough** - Lines 1-4 are the docstring only.

### `backend/app/audit/writer.py`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-05, T-09, T-15, T-18, T-21,
DV-04, contract 4 · **Size:** 49 lines

**What it is for** - The one function that appends a row to D5. If the row cannot be
written it raises, and the caller must not carry out the action. An action with no
record is exactly the gap we want to avoid.

**Connections** - "Called by:" `harness/guard.py`, `dispatch/service.py`,
`dispatch/killswitch.py`, `advisor/service.py`, `cms/service.py`. "Calls:"
`db.connect("audit_append")`, `alerts.detector.observe`. "Writes:" `audit_log`.

**Walkthrough**

- `MAX_ARG_CHARS` (line 23). 4000.
- `AuditUnavailable` (lines 26-27).
- `_cap(arguments)` (lines 30-34). Serialises the arguments. If longer than 4000
  characters it stores a marker and the first 4000 characters, so a huge input cannot
  bloat the log.
- `record(event)` (lines 37-49).

```python
conn.execute(
    "INSERT INTO audit_log (phase, user_id, agent_session, capability_id, "
    "tool, arguments, verdict, approver, prev_hash, hash) "
    "VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, '', '')", (...))
```

  `prev_hash` and `hash` are sent as empty strings. The trigger `audit_chain`
  overwrites them and also sets `ts`. The app cannot choose them (DV-04). Any
  exception is logged and turned into `AuditUnavailable`. The burst detector is
  called only after a successful insert.

The trigger, from `db/migrations/001_schema.sql`:

```sql
PERFORM pg_advisory_xact_lock(hashtext('app.audit_log'));
SELECT hash INTO prev FROM app.audit_log ORDER BY id DESC LIMIT 1;
NEW.prev_hash := coalesce(prev, repeat('0', 64));
NEW.ts := clock_timestamp();
```

An **advisory lock** is a named lock the code chooses; here it makes writers take
turns.

Who handles `AuditUnavailable`:

- The guard denies the call (`E_INTERNAL`). Fail closed before anything runs.
- Dispatch, for the `result` row, can only log at CRITICAL: the action already
  happened.
- Advisor, catalog and kill switch let it propagate, so the request fails with 500
  before the change.

**Security notes** - `audit_append` has no SELECT, UPDATE or DELETE grant. Stolen use
of this role can add rows, not rewrite history.

**Weak points**

- Human and admin rows are written **before** the change. If the change then fails,
  the log says it happened: `cms.decide` writes `applied` before applying, and
  `killswitch.set_state` writes `OK` before the update.
- Any code holding the `audit_append` password can add rows that name any user. The
  chain proves rows were not changed, not that they were true.

**Check yourself**

- *Why two rows per tool call?* The first shows what was proposed and decided, the
  second what happened. A proposal without a result is a warning sign.
- *Database down: does a registration still happen?* No. The proposal row fails and
  the guard denies.

### `backend/app/audit/alerts.py`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-05 (detective), runbook
A1/A2 · **Size:** 81 lines

**What it is for** - Watches new audit events and raises an alert when blocked calls
come in a burst. A burst suggests injected text is pushing the agent toward forbidden
actions. It only alerts; a human decides whether to use the kill switch.

**Connections** - "Called by:" `audit/writer.record` (`observe`),
`api/portal.audit_view` (`detector.recent`). "Writes:" logger `uniguide.alert`.

**Walkthrough**

- `BLOCKED_CODES` (lines 26-27). Token, taint, unknown tool, denied, confirm, step
  limit, kill switch, budget, rate limit.
- Thresholds (lines 28-30). 5 per user, or 20 overall, within 60 seconds.
- `is_blocked(verdict)` (lines 33-34).

```python
def is_blocked(verdict: str) -> bool:
    return (verdict.startswith("denied")
            or any(verdict.endswith(c) for c in BLOCKED_CODES))
```

- `Alert` (lines 37-43). Time, kind (`burst_user` or `burst_global`), user, count,
  window.
- `BurstDetector.__init__` (lines 46-55). Per-user and global queues of times, "last
  alerted" times, the last 200 alerts, a lock.
- `observe(event)` (lines 57-78). Ignores `human` and `admin` rows and non-blocked
  verdicts. Adds the time to both queues, drops entries older than the window, fires
  at most one alert per scope per window, and logs each as one JSON line.
- `detector` (line 81). The shared instance.

**Security notes** - "Alert, do not act" avoids a second attack: if the detector
stopped the service itself, one user could take it down on purpose by causing
refusals.

**Weak points**

- **Bad capability tokens are missed.** Dispatch records them as
  `E_TOKEN:<reason>` (for example `E_TOKEN:replay`). That does not start with
  `denied` and does not *end* with `E_TOKEN`, so `is_blocked` returns False. A burst
  of forged or replayed tokens raises no alert.
- A normal drop request is logged as `denied:E_CONFIRM_REQUIRED`, so it counts. Five
  in a minute raise a false alert.
- Refused admin actions (`phase="admin"`) are ignored.
- Chat rate-limit and budget refusals are not audit rows, so they are never counted.
- Alerts and counters are in memory and lost on restart. Nothing notifies a person;
  someone must read the logs or the admin page.

**Check yourself**

- *Why a sliding window instead of a total count?* We care about many in a short
  time, not many over a term.

### `backend/app/audit/verify.py`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-05, T-09, invariant 9 ·
**Size:** 80 lines

**What it is for** - Recomputes the whole hash chain to find tampering, and serves
the newest rows to the admin page. A chain nobody checks protects nothing.

**Connections** - "Called by:" `audit/__main__.py`, `api/portal.audit_view`
(`recent`), the verification tests. "Calls:" `db.connect("audit_reader")`,
`contracts/audit.row_hash`. "Reads:" `audit_log`.

**Walkthrough**

- `ChainRow` (lines 21-34), `ChainReport` (lines 37-42).
- `verify_rows(rows)` (lines 45-58). Start with the genesis hash. For each row:
  `prev_hash` must equal the previous hash, and the recomputed hash must equal the
  stored one. Stop at the first bad row and report its ID.

```python
for r in rows:
    n += 1
    if r.prev_hash != prev:
        return ChainReport(False, n, r.id, "prev_hash does not link ...")
    expected = row_hash(id=r.id, ts=r.ts, ...)
    if r.hash != expected:
        return ChainReport(False, n, r.id, "row content does not match its hash")
    prev = r.hash
```

- `SELECT_CHAIN` (lines 61-62). Reads rows in ID order, `arguments::text`.
- `load_rows` (lines 65-67). All rows.
- `recent(limit)` (lines 70-80). Clamps the limit to 1-500, returns newest first as
  dictionaries with times as ISO text. `portal` asks for 200.

**Security notes** - The reader role can only SELECT. Arguments are returned as text;
the UI must escape them so a stored `<script>` cannot run in an admin's browser.
The verification test (`tests/verification/test_vt_data.py`) edits a row as database
superuser and checks that the verifier names that row.

**Weak points**

- **Cutting off the newest rows is not detected.** The remaining chain is still
  valid, because nothing records the expected last hash or row count.
- A database superuser can rewrite a row and recompute all later hashes. There is no
  copy of the latest hash kept outside the database.
- **False alarm under load (reproduced, see the database chapter).** The row ID is
  assigned before the trigger takes its lock, so concurrent inserts can chain out of
  ID order. In a throwaway database, 1600 inserts from 8 writers left 13 broken
  links, which the verifier would report as tampering.
- `load_rows` reads the whole table into memory, and the role's 10 s statement
  timeout applies.

**Check yourself**

- *Can the chain detect deletion of a middle row?* Yes. The next row's `prev_hash`
  no longer matches.
- *Of the last row?* No. That is a known limit.

### `backend/app/audit/__main__.py`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-05, T-09 · **Size:** 23 lines

**What it is for** - The command line check:
`docker compose exec backend python -m app.audit verify`.

**Connections** - "Calls:" `verify.load_rows`, `verify.verify_rows`.

**Walkthrough**

- `main(argv)` (lines 10-19). Wrong arguments: usage text, exit code 2. Intact chain:
  prints the row count, exit 0. Broken: prints the first bad ID and reason, exit 1.
- Entry guard (lines 22-23). Passes the code to `sys.exit`.

**Security notes** - Exit codes let a script or scheduled job react.

**Weak points** - Nothing in the repository's compose file runs it on a schedule.
It is a manual check.

**Check yourself**

- *What does exit code 1 mean and what do you do?* The chain is broken at the printed
  ID; treat it as an incident and follow `docs/runbook.md`.

## Build files

A **supply-chain attack** is bad code arriving through something we download. The
defence here is **pinning**: name the exact version and the exact content hash of
everything (C-03).

### `backend/Dockerfile`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-14, SF-01, SF-17,
SF-19, DV-16 · **Size:** 16 lines

**What it is for** - The recipe for the backend container image. It decides what is
inside the box that holds the database passwords.

**Connections** - "Called by:" `docker-compose.yml` (`build: ./backend`) and the CI
`images` job. "Reads:" `requirements.lock`, `app/`.

**Walkthrough**

- Line 2: base image pinned by **digest** (a hash of the image). A tag such as
  `3.12` can be moved; a digest cannot.
- Line 6: apply Debian security updates newer than the base (SF-19).
- Line 7: no `.pyc` files, unbuffered logs, no pip cache or version check.
- Line 8: create user `app` (UID 10001) with no login shell.
- Lines 9-12: install only locked, hashed packages.

```dockerfile
COPY requirements.lock .
RUN pip install --require-hashes --no-deps -r requirements.lock
```

  `--require-hashes` refuses a file whose hash differs. `--no-deps` stops pip adding
  anything not listed.

- Line 14: copy the code. Line 15: run as the unprivileged user.
- Line 16: start uvicorn on port 8000 without a `Server` header. One worker, which
  the in-memory replay store and rate limiter rely on.

**Security notes** - Compose adds more: read-only file system, all Linux capabilities
dropped, no new privileges, memory and process limits, no published port.

**Weak points**

- `apt-get upgrade` makes two builds on different days differ. This is a recorded
  trade-off (DV-16); the per-build SBOM (software bill of materials, a parts list)
  records the result.
- pip stays in the final image; there is no multi-stage build.
- Adding `--workers 2` to line 16 would silently weaken replay protection and rate
  limits.

**Check yourself**

- *Why a digest and not a tag?* So the same line always means the same bytes.
- *Why non-root?* A bug that runs code then has fewer powers.

### `backend/requirements.in`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, SF-12, SF-13 ·
**Size:** 12 lines

**What it is for** - The nine direct dependencies a human chose. `make lock` turns it
into the lock file.

**Connections** - "Called by:" `Makefile` target `lock`. New packages follow the
admission rule in `docs/admission-log.md`.

**Walkthrough** (lines 4-12)

| Package | Use | Note |
|---|---|---|
| `fastapi==0.165.0` | web framework | raised for SF-12 |
| `uvicorn==0.32.0` | web server | |
| `pydantic==2.9.2` | validation | all contracts |
| `sqlalchemy==2.0.36` | database toolkit | see weak points |
| `psycopg[binary]==3.2.3` | Postgres driver | `db.py` |
| `pgvector==0.3.6` | vector column support | |
| `openai==1.54.3` | model API client | |
| `PyJWT[crypto]==2.15.1` | JWTs | raised for SF-13 |
| `httpx==0.27.2` | HTTP client | held for openai |

**Security notes** - The comments record why versions moved: old versions had public
advisories.

**Weak points**

- `sqlalchemy` is not imported anywhere under `backend/app`. It is extra code in the
  image (and pulls in `greenlet`) with no use.
- `numpy` is imported by `indexer/` but is not listed here. It arrives only because
  `pgvector` depends on it.

### `backend/dev-requirements.in`

**Owner:** Mikhael Khalil (test harness), Mostafa Abdelwahed ·
**Controls/threats:** C-03 · **Size:** 4 lines

**What it is for** - Test-only dependencies, kept out of the runtime image.

**Connections** - "Called by:" `make lock`.

**Walkthrough** - Line 2, `-c requirements.lock`, is a **constraint**: shared packages
must use the same versions as the runtime. Line 3 pins `pytest==9.2.0` (raised from a
version with an advisory).

**Security notes** - The Dockerfile never reads the dev files, so test tools cannot
be used by an attacker inside the running container.

### `backend/requirements.lock` and `backend/dev-requirements.lock`

- `backend/requirements.lock`
- `backend/dev-requirements.lock`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-12, T-14 ·
**Size:** 769 and 26 lines

**What they are for** - Machine-generated lists of every package, direct and
indirect, with an exact version and the allowed SHA-256 hashes. Never edit by hand.

**Connections** - "Written by:" `make lock` (`uv pip compile --generate-hashes`).
"Read by:" the Dockerfile (runtime lock only), `make venv`, CI test jobs,
`pip-audit` (known vulnerability scan), `scripts/check_pins.py`.

**Walkthrough** - Each entry looks like this:

```text
iniconfig==2.3.1 \
    --hash=sha256:67f4b9c5... \
    --hash=sha256:9121e2c1...
    # via pytest
```

Several hashes exist because one version has several files (one per platform).
`# via` says which package asked for it. Text after `;` limits a package to some
platforms.

The runtime lock holds: annotated-doc, annotated-types, anyio, certifi, cffi, click,
colorama, cryptography, distro, fastapi, greenlet, h11, httpcore, httpx, idna, jiter,
numpy, openai, opentelemetry-api, pgvector, psycopg, psycopg-binary, pycparser,
pydantic, pydantic-core, pyjwt, sniffio, sqlalchemy, starlette, tqdm,
typing-extensions, typing-inspection, tzdata, uvicorn. The dev lock holds: colorama,
iniconfig, packaging, pluggy, pygments, pytest.

**Security notes** - If someone replaces a package file on the download server, the
hash no longer matches and the build stops. A version number alone would not stop
that.

**Weak points**

- `scripts/check_pins.py` splits the lock only before lines containing `==`. A line
  such as `somepkg>=1.0` added after another entry is glued to that entry's block and
  passes the gate. `pip install --require-hashes` would still refuse it at build
  time.
- Hashes prove we got the same file as at lock time. They do not prove that file was
  honest.

**Check yourself**

- *Difference between `.in` and `.lock`?* `.in` is what we asked for; `.lock` is
  everything we get, frozen with hashes.
- *How do you upgrade a package?* Edit the `.in`, run `make lock`, then `make audit`,
  and review the diff.

## Questions to be ready for

1. **Trace identity from browser to database.** BFF session, login JWT,
   `verify_request`, `Principal.subject`, capability `sub`,
   `set_config('app.current_student_id')`, RLS.
2. **The model is fully controlled by an attacker. What can it still do?** Propose
   the seven tools for the logged-in student only, through the guard. It cannot
   approve petitions, name another student or choose an email address.
3. **Which parts are dev stand-ins?** The SSO issuer, MFA, and the single-process
   replay store (DV-10).
4. **What would you fix first?** Reasonable choices from this chapter: the missed
   `E_TOKEN:<reason>` alerts, the missing upload rate limit, tail truncation of the
   audit log, and the admin page counting allowed calls as blocked.
