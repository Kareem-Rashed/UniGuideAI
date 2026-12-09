# End-to-end workflows

This chapter follows every journey through the system, one hop at a time. Each hop
names the file, the function and the line numbers. It also says what data is passed,
which identity or database role is used, what is checked, and what comes back when the
check fails.

## How this part works

Read this section first. Every journey reuses the same building blocks.

### The processes

```
 Browser
   |  cookie ug_sid + header x-csrf-token
   v
 frontend (Next.js "BFF", 127.0.0.1:3000)                  net_edge
   |  Authorization: Bearer <JWT>
   v
 backend (FastAPI, one process)  -------- HTTPS ------>  model provider
   |          |                    |
   | net_app  | net_data           | net_mcp (mTLS)
   v          v                    v
 qllm-worker  postgres <--------- mail-mcp ---- SMTP ---> mailpit
 (no secrets) (all data stores)   (mail_reader role)     (UI on :8025)
```

- **BFF** means "backend for frontend". It is a small server that sits between the
  browser and the real backend. The browser never talks to the backend directly.
- **mTLS** (mutual TLS) means both ends of the connection show a certificate.

### The identities

Four kinds of identity appear in the journeys.

| Identity | Proof it carries | Who checks it |
|---|---|---|
| Browser session | signed cookie `ug_sid` | BFF |
| Person | RS256 JWT, 30 min | backend |
| Agent, one call | HS256 capability, 60 s | Tool dispatch |
| Dispatch to mail | HMAC capability, 60 s | mail-mcp |

- A **JWT** (JSON Web Token) is a small signed JSON object. Anyone can read it. Only
  the holder of the signing key can create a valid one.
- **RS256** signs with a private key and verifies with a public key. **HS256** uses one
  shared secret for both.
- **HMAC** is a keyed hash. It proves the sender knew the secret key.

### The database roles

The backend never connects to Postgres as one powerful user. Each job logs in as its
own role (`backend/app/db.py`, `connect`, lines 26-52).

```python
with conn.transaction():
    if student_id is not None:
        conn.execute("SELECT set_config('app.current_student_id', %s, true)",
                     (student_id,))
```

The third argument `true` means "only for this transaction". So one request's identity
cannot leak into the next. **RLS** (row-level security) policies then filter rows by
that setting. `connect` raises `ValueError` for an unknown role or a badly shaped ID
(lines 30-35).

| Role | Used for |
|---|---|
| `retriever` | vector search (D3), session memory (D7) |
| `dispatch_rw` | tool reads; writes only through SQL functions |
| `advisor_rw` | advisor queue and decisions |
| `ingest_writer` | uploads and syllabi (D1) |
| `indexer` | builds the vector index |
| `catalog_admin` | catalog change requests and catalog writes |
| `flag_admin` | kill switch toggle |
| `audit_append` | INSERT into the audit log (D5) |
| `audit_reader` | read the audit log |
| `spend_ledger` | read and append model usage rows |
| `mail_reader` | used only by mail-mcp: one student's email |

### The common front door

Almost every browser request goes through the same three gates. Later journeys call
this "the front door" and do not repeat it.

```
Browser            BFF [...path].ts          Backend
   | POST /api/x        |                        |
   | cookie, csrf       |                        |
   |------------------->| matchRoute    else 404 |
   |                    | getSession    else 401 |
   |                    | role          else 403 |
   |                    | csrfOk        else 403 |
   |                    | validate body else 400 |
   |                    | Bearer JWT             |
   |                    |----------------------->| verify_request  else 401
   |                    |                        | require_<role>  else 403
   |                    |                        | pydantic body   else 400
```

1. `frontend/lib/client.ts`, `api` (15-41). Sends to `/api/<path>` with
   `x-csrf-token`. **CSRF** (cross-site request forgery) is another website making your
   browser send a request. The token stops it because the other site cannot read it.
2. `frontend/pages/api/[...path].ts`, `handler` (13-40):
   - `matchRoute` (17), list in `frontend/lib/server/routes.ts` (22-50). A method and
     path not on the list gets 404 `E_NOT_FOUND`.
   - `getSession` (20). No session: 401 `E_AUTH`.
   - Role check (22). Wrong role: 403 `E_DENIED`.
   - POST only: `csrfOk` (24), 403 `E_AUTH`; `validate` (25), 400 `E_INVALID`.
3. `frontend/lib/server/backend.ts`, `callBackend` (30-58). Adds only the JWT. It never
   forwards browser headers or cookies. Redirects are errors. Timeout 270 s. A network
   failure becomes 502 `E_UPSTREAM`.
4. `backend/app/security/__init__.py`, `verify_request` (17-30). Needs a `Bearer`
   token of at most 4096 characters. Then `Verifier.verify` in
   `backend/app/security/sso.py` (80-103).
5. `backend/app/api/auth.py`, `require_student` / `require_advisor` / `require_admin`
   (44-62). Admins also need `"mfa"` in the `amr` claim. `amr` is the list of login
   methods used.
6. Errors are always `{"code": "E_..."}` and nothing else
   (`backend/app/api/errors.py` 19-27, `backend/app/main.py` 30-34).

## 1. System boot

### The operator's steps

```
make env -> make certs -> make models -> make up -> make index
  .env       certs/       models/cache    containers   D3 vectors
```

```
Operator      Host files        postgres            other containers
   | make env     |                 |                      |
   |------------->| .env            |                      |
   | make certs   |                 |                      |
   |------------->| certs/          |                      |
   | make models  |                 |                      |
   |------------->| hashes checked  |                      |
   | make up      |                 |                      |
   |------------------------------->| 001..007, seed       |
   |                                | healthy ------------>| backend starts
   | make index                     |                      |
   |------------------------------------------------------>| python -m
   |                                |<--- chunks ----------|  app.indexer
```

**1. Secrets.** `Makefile` target `env` (line 11).
- Data: every `change-me` in `.env.example` becomes `openssl rand -hex 24`
  (48 characters).
- Check: refuses to overwrite an existing `.env`.
- The model API key is not generated. A person types it.

**2. Certificates.** `scripts/dev_certs.sh`.
- Creates a dev certificate authority (lines 18-21), then a server certificate for
  `mail-mcp` (33) and a client certificate for `tool-dispatch` (34).
- Each container gets its own folder (38-40). The CA private key goes to `certs/ca/`
  and is never mounted.
- Idempotent: exits 0 if certificates exist, unless `FORCE=1` (11-13).
- The leaf certificates last 90 days (line 29).

**3. Models.** `make models` runs `scripts/model_lock.py fetch`.
- `fetch` (66-84) downloads each file from the pinned Hugging Face commit into a
  `.part` file, checks size and SHA-256, then renames it.
- `verify_model_dir` (49-63) refuses extra files and pickle formats. **Pickle** is a
  Python format that can run code when loaded.
- Failure: exit 1, nothing is renamed into place.

**4. Containers.** `docker-compose.yml`.
- Hardened block (lines 5-12): read-only filesystem, user 10001, no capabilities,
  no new privileges, process limit.
- Networks (14-19). `net_app`, `net_data` and `net_mcp` are `internal`, so they have no
  route to the internet.
- Variables written `${NAME:?set in .env}` stop compose if missing.
- `backend` waits for postgres to be healthy (83-84).

**5. Database first start.** Postgres runs every file in
`/docker-entrypoint-initdb.d` in name order, only when the data volume is empty.

| File | What it does |
|---|---|
| `001_schema.sql` | tables, audit chain trigger, kill switch row |
| `002_rules.sql` | register, drop, petition and decide functions |
| `003_roles_rls.sql` | roles, grants, RLS policies |
| `004_login.sh` | LOGIN and password per role, from the environment |
| `005_seed.sh` | verifies and loads synthetic data |
| `006_ops.sql` | spend ledger, three more roles |
| `007_login_ops.sh` | LOGIN for those three |

- Identity: the database owner (superuser), only at initialisation.
- Failure: a role with no password stays `NOLOGIN` (004 lines 15-16). The component
  that needs it then fails at connect time.
- `005_seed.sh` runs `sha256sum --check --strict` (12). A mismatch exits 1 and nothing
  is loaded.
- Passwords are fixed when the volume is created. Changing `.env` later needs
  `docker compose down -v`.

**6. Backend start.** `backend/app/main.py`.
- `Settings.from_env` (17; `config.py` 25-36). A bad `LLM_MODE` stops the process.
- Routers are added (23-27).
- Most heavy things are **lazy** (created on first use): the SSO key pair
  (`sso.py` 135-150), the harness (`api/chat.py` 60-65), the embedder
  (`indexer/runtime.py` 14-16), the mail client (`dispatch/service.py` 57-61).

**7. Worker start.** `qllm_worker/server.py`, `_warm_up` (32-48).
- In `model` mode a background thread verifies every Qwen file hash and loads it
  (`model_inference.py`, `_load_engine` 227-254).
- Failure: it logs the exception type only. `/healthz` still says ok. Later uploads
  get 500 `E_INTERNAL`, and the upload is marked failed.

**8. mail-mcp start.** `mail_mcp/server.py`, `main` (214-225) and `load_config`
(88-108).
- Refuses to start (exit 2) if the SMTP host is not allow-listed, the HMAC key is
  short, the database password is a placeholder, or a TLS file is missing.
- Serves HTTPS with `ssl.CERT_REQUIRED` (223-224).

**9. Index.** `make index` runs `python -m app.indexer` in the backend.
- `reindex_all` (`indexer/indexer.py` 87-93) as role `indexer`.
- The seed loads courses and syllabi but no vectors. Until this step, retrieval
  returns nothing.

**A point to be exact about.** `IMPLEMENTATION.md` 6.6 says the mail tool definition
is checked at startup. In the code it is checked when the first email opens an MCP
session (`dispatch/mcp_client.py` 93-103). The effect is still fail closed: no email
is sent on a mismatch.

## 2. Login and session

```
Browser          BFF session.ts             Backend auth.py / sso.py
  | POST /api/session {username}               |
  |---------------->| sameOrigin else 403      |
  |                 | regex      else 400      |
  |                 | POST /v1/auth/dev-login  |
  |                 |------------------------->| prod? 404
  |                 |                          | DIRECTORY lookup else 401
  |                 |<--- JWT, role, user -----| sign RS256
  |                 | store JWT in memory      |
  |<-- Set-Cookie ug_sid, {user,role,csrf} ----|
```

**1. Form.** `frontend/pages/login.tsx`, `submit` (31-39). Sends `{username}`. There is
**no password**. This is a development stand-in for a university login.

**2. BFF.** `frontend/pages/api/session.ts`, `handler` POST branch (20-30).
- Check: `sameOrigin` (22; `lib/server/session.ts` 103-112). There is no session yet,
  so there is no CSRF token. The `Origin` header must name this host.
- Check: username matches `^[a-z0-9_-]{1,32}$` (24).
- Fails: 403 `E_AUTH` or 400 `E_INVALID`.

**3. Backend call.** `lib/server/backend.ts`, `devLogin` (69-79). Any non-200 or
unexpected shape returns `null`, and the BFF answers 401 `E_AUTH`.

**4. Issue.** `backend/app/api/auth.py`, `dev_login` (75-84).
- Check: `UNIGUIDE_ENV=prod` gives 404.
- Body check: `^[a-z0-9]{1,32}$` (70-72).
- `DevIssuer.issue` (`sso.py` 110-121) looks the name up in `DIRECTORY` (55-61):
  `malek` 2026014, `nour` 2026002, `advisor1` ADV001, `admin1` ADM001,
  `admin2` ADM002.

```python
claims = {
    "iss": ISSUER, "aud": AUDIENCE, "sub": entry.subject, "role": entry.role,
    "sid": str(uuid.uuid4()), "jti": str(uuid.uuid4()),
    "iat": t, "exp": t + LIFETIME_SECONDS,
    "amr": ["pwd", "mfa"] if entry.role == "admin" else ["pwd"],
}
```

- `sub` is who they are. `sid` is this login session; it becomes the "agent session"
  in memory, audit rows and spend rows. `jti` is a unique token ID.

**5. Session.** `lib/server/session.ts`, `createSession` (66-80).
- A random 32-byte session ID and a random CSRF token.
- The JWT stays in a `Map` in server memory.
- The cookie is `id.HMAC(id)` with `HttpOnly; SameSite=Strict`, plus `Secure` in
  production builds (57-60). `HttpOnly` means page scripts cannot read it.
- Fails closed: a missing or short `SESSION_SECRET` throws (28-35), which shows as a
  500.

**6. Later requests.** `getSession` (82-94) compares the cookie MAC in constant time,
looks up the ID, and deletes it if expired (30 minutes, not sliding).

**7. Backend verification on every call.** `Verifier.verify` (`sso.py` 80-103).
- Algorithm is pinned to RS256 (83). The token header cannot choose it.
- Required claims (84). Zero clock leeway (85).
- `sub` must match the shape for its role (89-91). `sid` must be a UUID (92-97).
- A lifetime over 30 minutes is rejected (98-99).
- Fails: `InvalidToken` becomes 401 `E_AUTH`.

**8. Logout.** `components/Layout.tsx` `logout` calls `DELETE /api/session`.
`session.ts` handler (32-36) checks CSRF and calls `destroySession` (96-100). The JWT
is not revoked in the backend, but it never left the BFF.

A restart of the backend creates a new key pair, so every JWT becomes invalid. A
restart of the frontend empties the session map. Both sign everyone out.

## 3. A plain question with retrieval

Example: a student asks "What are the prerequisites for CSCE-4502?".

```
Browser  BFF  chat.py   Harness          retriever/DB      model provider
  |------>|----->| gate: sid, 15/min
  |       |      |-------->| retrieve -------->| embed query
  |       |      |         |                   | RLS filtered top 5
  |       |      |         |<------ chunks ----|
  |       |      |         | memory.load ----->| D7 (retriever)
  |       |      |         | build segments 22-26, set taint
  |       |      |         | llm.complete ---- ledger ----------->|
  |       |      |         |<-------------------------- text -----|
  |       |      |         | if clean: memory.save
  |<------|<-----|<--------| {reply_markdown, tool_events, tainted}
  | SafeMarkdown: marked -> DOMPurify
```

**1. Page.** `frontend/pages/chat.tsx`, `sendText` (58-70). Sends `{message}`, at most
2000 characters.

**2. Front door.** Route `chat`, role `student` (`routes.ts` 24-25).

**3. Route.** `backend/app/api/chat.py`, `chat` (76-79) after `require_student`.
- Body: `ChatIn` (31-33), strict, 1 to 2000 characters, no extra fields. So a client
  cannot send a `student_id`.
- `_gate` (68-73): a session ID must exist (401 `E_AUTH`); `limiter.allow(subject)`
  allows 15 per rolling minute (`limits/ratelimit.py` 23-32), else 429
  `E_RATE_LIMIT`.
- Passes `student_id=who.subject`, `session`, `message` to `run_turn`.

**4. Turn start.** `harness/loop.py`, `run_turn` (70-76).
- A fresh `TurnTaint` (71). **Taint** is a flag that says "untrusted free text has
  entered this turn".
- `session_state(session)` (72; `guard.py` 69-73) holds facts earned this session.

**5. Retrieval.** `_retrieve` (61-68), then `_LazyRetriever.retrieve`
(`chat.py` 48-53), then `PgRetriever.retrieve` (`retrieval/retriever.py` 36-44).
- The query is cut to 2000 characters.
- It is turned into a 384-number vector by the local bge-small model
  (`indexer/embedder.py`, `embed` 218-229). The files are hash-checked at load
  (`verify` 50-61). Nothing is sent to the provider for this.
- DB role `retriever`, with `app.current_student_id` set.

```sql
SELECT chunk_id, source, ref_id, content
  FROM chunks
 WHERE (source = 'catalog' OR owner_student_id = app.current_student())
 ORDER BY embedding <=> %s::vector
 LIMIT %s
```

- `<=>` is cosine distance. The `WHERE` runs inside the search, before ranking. The
  RLS policy `retrieve_filter` (`003_roles_rls.sql` 118-119) says the same thing again.
- Fails: any exception, including a tampered model, is logged and the turn continues
  with no chunks (66-68). The service stays up, but answers have no catalog context.

**6. Memory.** `harness/memory.py`, `load` (26-34), role `retriever`.
- First it deletes this student's rows for **every other session** (29). That is how
  "session end" is implemented.
- Then it reads this session's summary. Failure: continue without memory.

**7. Context.** `harness/context.py`, `initial_messages` (23-34).
- System message: `SYSTEM_PROMPT` (`prompt.py` 8-25).
- User message: the text in `<user_message>`, each chunk in
  `<retrieved_data source="...">`, then `<session_memory>`.
- `_neutralize` (`contracts/context.py` 28-30) turns `<` and `>` into entities, so
  content cannot close a tag and pretend to be something else.
- Any `syllabus` chunk marks the turn tainted (28-30).

**8. Model call.** `loop.py` line 80, `Llm.complete` (`llm/__init__.py` 179-222).
- `stub` mode: a fixed reply, no network (182-183). This is the compose default.
- `replay` mode: a saved answer keyed by a hash of the request (185-190).
- `live` mode: journey 13.
- Fails: `BudgetExceeded` ends the turn with `E_BUDGET`; `LlmUnavailable` with
  `E_UPSTREAM` (81-84). The student sees a fixed sentence from `FALLBACK` (31-36).

**9. Answer.** No tool calls (85-90). The reply is cut to 8000 characters. It is saved
to memory only if the turn is clean (88-89; `memory.save` 36-46 keeps the last 2000
characters).

**10. Render.** `chat.tsx` `push` (53-56), `components/SafeMarkdown.tsx` (6-14),
`lib/sanitize.ts` `renderUntrustedMarkdown` (10-23): Markdown to HTML, then DOMPurify
with a tag allow-list and **no attributes**. So no links, images or event handlers.

No audit row is written for a plain question. The audit log records tool calls and
human or admin actions, not chat text.

## 4. Register

Example: "Register me for CSCE-3104-01".

```
Model       loop        guard                 dispatch                DB
  | tool_call |            |                      |                    |
  |---------->| decide --->| step, tool, args     |                    |
  |           |            | role, taint          |                    |
  |           |            | mint 60 s capability |                    |
  |           |            | audit "proposal" ---------------------->D5
  |           |<-- token --|                      |                    |
  |           | run(token) ---------------------->| parse args again   |
  |           |                                   | verify capability  |
  |           |                                   | kill switch ------>|
  |           |                                   | app_register ----->| rules
  |           |                                   | audit "result" --->D5
  |           |<-------------- ToolResult --------|                    |
  |<----------| tool message (wrapped), next step                      |
```

**1. Proposal.** The model returns a tool call: a name and a JSON **string** of
arguments (`llm/__init__.py` 42-46, 128-134). It has executed nothing.

**2. Loop.** `loop.py` 98-100 hands it to the guard with `student_id` from the JWT,
`role="student"`, the session, the current taint and the step number.

**3. Guard.** `harness/guard.py`, `PolicyGuard.decide` (90-126). Checks in order:

| Line | Check | Refusal code |
|---|---|---|
| 93 | step above 5 | `E_STEP_LIMIT` |
| 95 | tool not in `TOOLS` | `E_UNKNOWN_TOOL` |
| 98-102 | strict schema | `E_INVALID` |
| 103 | caller is a student | `E_DENIED` |
| 106 | tainted turn and register or drop | `E_TAINTED` |

- `parse_args` (`contracts/tools.py` 115-121) validates `RegisterSectionArgs`:
  `section_id` must match `^[A-Z]{4}-[0-9]{4}-[0-9]{2}$`; extra keys are forbidden.
- There is no `student_id` field to forge.

**4. Capability.** `security/tokens.py`, `mint_capability` (60-70). A **capability
token** is permission for exactly one action. Claims: `sub` (student), `act`
(`svc-uniguide-agent`), `tool`, `args_sha256`, `aud` (`tool-dispatch`), `iat`, `exp`
(+60 s), `jti`, `session`. Signed with a key derived from `CAPABILITY_SIGNING_KEY`
(`keys.py` 30-32).

**5. Proposal audit row.** `guard.py` `_decided` (135-142).
- Role `audit_append`. Verdict `allowed` or `denied:<code>`.
- Fails closed: if the row cannot be written, the verdict becomes `E_INTERNAL` and the
  tool does not run (140-141).

**6. Dispatch.** `dispatch/service.py`, `Dispatcher.run` (65-105). It trusts nothing
except the token.
- Tool exists (66-68). Arguments parsed **again** (69-73).
- `verify_capability` (`tokens.py` 73-102): header type `cap+jwt`, HS256 signature and
  audience, claim shape, not expired, lifetime at most 60 s, same tool, same argument
  hash, `jti` not used before (`replay.py` 23-34).
- Fails: a result row with `E_TOKEN:<reason>` and user `unknown` (76-80). The client
  sees only `E_TOKEN`.

**7. Kill switch.** Lines 90-94, only for tools with a side effect.
`killswitch.assert_off` (41-43). Refusal `E_KILL_SWITCH`.

**8. The write.** `_t_register_section` (150-154), then `_rule` (145-148).
- Role `dispatch_rw`, `app.current_student_id = claims.sub`.
- `SELECT app_register(%s)` with a bound parameter. **Bound** means the value travels
  separately from the SQL text, so it can never become SQL.

**9. SQL rules.** `db/migrations/002_rules.sql`, `app_register` (33-89). It is
`SECURITY DEFINER`: it runs with its owner's rights (`app_definer`), so
`dispatch_rw` needs no write grant on any table.

| Line | Rule | Code |
|---|---|---|
| 40 | student exists | `E_AUTH` |
| 41 | section ID shape | `E_INVALID` |
| 44-49 | section exists, row locked | `E_NOT_FOUND` |
| 52 | per-student lock | (waits) |
| 54-57 | not already in the course | `E_ALREADY_ENROLLED` |
| 59-61 | no active hold | `E_HOLD` |
| 63-70 | prerequisites at grade C or better | `E_PREREQ` |
| 72-77 | at most 18 credits | `E_CREDITS` |
| 79-84 | open seat | `E_SEATS` |
| 86-88 | insert, bump seats | `OK` |

- `FOR UPDATE` and the advisory lock stop two requests both taking the last seat or
  both passing the credit check.
- An approved petition of the right kind waives exactly one rule. Holds are never
  waived.

**10. Result.** `_code` (42-44) maps anything unexpected to `E_INTERNAL`. A result
audit row is written (86-88, 107-116). If that write fails it is logged as critical;
the enrollment has already happened.

**11. Back to the model.** `loop.py` 103: `state.learn` records that an
`enrollment_confirmed` email is now allowed (`guard.py` 53-54). `tool_message`
(`context.py` 37-45) wraps the typed result. The model then writes its answer.

**What "5 steps" really counts.** The `for step` loop (`loop.py` 78) counts **model
replies**, not tool calls. One reply may contain several calls, and all of them get
the same step number (98-110).

## 5. Drop with Confirm

A drop is destructive, so the model cannot finish it. A person must press a button.

```
Turn 1:  model -> guard: drop_section(X)
                  guard stores Pending(student, session, tool, hash(args))
                  audit "denied:E_CONFIRM_REQUIRED"
         reply: "Please confirm... Nothing has been dropped yet."

Turn 2:  Browser --Confirm--> /v1/chat/confirm {confirm_id, decision}
         ConfirmStore.approve (same student AND session)
         guard.mint_confirmed -> capability + audit "allowed:confirmed"
         dispatch: verify token -> kill switch -> ConfirmStore.consume
         app_drop(X) -> audit "result"
```

**1. Propose.** `guard.py` 116-120. `drop_section` has `needs_confirm`
(`tools.py` 101-102). The guard checks taint **first**, so a tainted turn cannot even
create a Confirm.

**2. Store.** `dispatch/confirm.py`, `ConfirmStore.request` (43-50). A random
`confirm_id`, valid 300 s, in process memory.

**3. End the turn.** `loop.py` 106-108 and 111-115. The reply text is written by the
code, not by the model.

**4. UI.** `chat.tsx` 133-142 shows the card with `pending.section_id`. `decide`
(84-93) posts `{confirm_id, decision}`. Note that the section ID is **not** sent back.
The server remembers it.

**5. Route.** `api/chat.py` `confirm` (82-86). Same gate: session and rate limit.
`ConfirmIn` (36-39) restricts the ID shape and the decision to `confirm` or `cancel`.

**6. Cancel path.** `Harness.confirm` 129-132, `cancel` (`confirm.py` 63-69). No tool
runs and no audit row is written.

**7. Approve.** `approve` (`confirm.py` 52-61). Returns `None` if unknown, expired,
already approved, or the student or session differ. The reply says nothing was
dropped, with code `E_NOT_FOUND` (`loop.py` 134-136).

**8. Mint.** `guard.mint_confirmed` (128-133). Taken from the stored arguments.

**9. Dispatch.** Same as register, plus lines 95-97: `consume` (`confirm.py` 71-79)
needs an **approved** record with the same student, tool and argument hash, and
deletes it. So even a guard bug that mints a drop token cannot drop without a real
Confirm.

**10. SQL.** `app_drop` (`002_rules.sql` 91-102). Locks the section, deletes only
`WHERE student_id = sid`. Nothing deleted: `E_NOT_ENROLLED`. Else `seats_taken - 1`.

**11. Reply.** `loop.py` 141-144. A fixed sentence. `learn` allows one
`drop_confirmed` email.

## 6. Petition submit (via the agent) and status

```
Student: "File a prerequisite waiver for CSCE-4502 because ..."
  model -> submit_petition{course_code, kind, justification}
  guard -> allowed (even in a tainted turn) -> capability
  dispatch -> kill switch -> app_submit_petition -> "OK:<id>"
  caps: <= 3 open, <= 5 per 24 h

Student opens /petitions            Student asks the agent
  GET /v1/petitions (dispatch_rw)     get_petition_status
  RLS own rows                        advisor notes -> untrusted_text
                                      turn becomes TAINTED
```

### Submit

**1. Schema.** `SubmitPetitionArgs` (`tools.py` 59-62): course code regex, `kind` is
one of `prereq_waiver`, `overload`, `closed_section`; justification 1 to 1000
characters.

**2. Guard.** Same as register. `submit_petition` is **not** `denied_when_tainted`
(`tools.py` 103-104). Filing a request that a person must decide is allowed.

**3. Dispatch.** `_t_submit_petition` (162-167), role `dispatch_rw`.

**4. SQL.** `app_submit_petition` (`002_rules.sql` 105-129).
- Re-checks student, course regex, kind, length, course exists (111-115).
- Per-student advisory lock (117), so parallel requests cannot pass the caps.
- 3 open: `E_PETITION_CAP` (118-120). 5 in the last day: `E_PETITION_RATE` (121-124).
- Inserts with `status='open'`. The student is `app.current_student()`.

**5. Result.** `PetitionCreated(petition_id)`. `learn` allows a `petition_submitted`
email for `P<id>` (`guard.py` 57-58).

### Status on the page

**1.** `frontend/pages/petitions.tsx` 12-13, GET `petitions`.

**2.** `api/portal.py` `my_petitions` (38-44). Role `dispatch_rw`. The SQL has no
`WHERE student_id`; the RLS policy `own_petitions` (`003_roles_rls.sql` 104) does it.
At most 50 rows.

**3.** The advisor note is shown as plain escaped React text (`petitions.tsx` 39).

### Status through the agent

`_t_get_petition_status` (169-177), at most 10 rows. Typed fields go in `data`.
Advisor notes go only in `untrusted_text`. `taints_turn` is set on the tool, so any
successful call taints the turn (`context.py` 38-40), with or without notes. After
that, register and drop are refused until the next message. The student's own
justification is not returned to the agent at all.

## 7. Advisor decision

```
Advisor page        BFF          portal.py       advisor/service.py     DB
  | GET queue ------->|------------>| require_advisor ->|  advisor_rw, RLS
  | POST decision --->| csrf        |                   |
  |                   |------------>| DecisionIn ------>| audit "requested" D5
  |                   |             |                   | app_decide_petition
  |                   |             |                   | audit outcome  D5
  |<------------------|<------------| 200 / 404 / 400   |
```

**1. Queue.** `advisor.tsx` 86-88, `portal.py` `advisor_queue` (55-57),
`advisor/service.py` `queue` (25-47).
- Role `advisor_rw` with `app.current_advisor_id` from the JWT `sub`.
- Policies `advisee_students`, `advisee_petitions`, `advisee_syllabi`
  (`003_roles_rls.sql` 124-131) show only assigned students.
- The "comparison" is built from the student's **latest** syllabus using only the four
  structured fields (31-43). `missing_topics` is always empty (known limit).

**2. Show.** `PetitionCard` (37-83). The justification is plain text (64).

**3. Decide.** `decide` (42-49) posts `{decision, note?}`. Route allow-list
`routes.ts` 35-38, role `advisor`.

**4. Backend.** `portal.py` `advisor_decide` (60-65). `DecisionIn` (49-52) is strict.
The path ID must be 1 to 9999999999. There is no GET that decides, so a link or an
image cannot approve anything. A GET gets 405.

**5. Service.** `decide` (50-63).
- Audit first: phase `human`, verdict `requested:<decision>`, `approver` = advisor.
  If this fails, the exception stops the request before any change.
- `SELECT app_decide_petition(%s, %s, %s)`.
- Audit again with the outcome.

**6. SQL.** `app_decide_petition` (`002_rules.sql` 132-146). The UPDATE matches only
an **open** petition whose student has this advisor. Otherwise `E_NOT_FOUND`, which
the route returns as 404. A table CHECK (`001_schema.sql` 109) keeps status,
advisor and time consistent.

**7. Effect.** Nothing is enrolled. The student must register again, and
`app_register` now sees the approved petition. The approval is never marked used. A
`closed_section` approval also raises the section capacity by one at registration
(`002_rules.sql` 83), and the capacity is not lowered on drop.

## 8. Syllabus upload to chunk

This is the highest-risk path: a file from outside, read by software.

```
Browser BFF  uploads.py  ingest/service        qllm-worker          DB / index
 |---->|--->| student -->| size, magic, name
 |     |    |            | mint OBO token
 |     |    |            | INSERT uploads 'pending' ------------> D1
 |     |    |            | POST bytes ------->| size, pages
 |     |    |            |   (net_app)        | visible text only
 |     |    |            |                    | Qwen, constrained
 |     |    |            |<-- 4 fields -------| validate
 |     |    |            | validate AGAIN
 |     |    |            | verify OBO
 |     |    |            | INSERT syllabi, 'parsed' ------------> D1
 |     |    |            | index_new_syllabus ------------------> D3
 |<----|<---|<-----------| 201 UploadView
```

**1. Page.** `frontend/pages/uploads.tsx`, `send` (28-39). Client checks (2 MB, starts
with `%PDF`) are for convenience only. Sends `{filename, content_b64}`.

**2. BFF.** `routes.ts` 29-30; body limit 3 MB (`[...path].ts` 9).

**3. Route.** `api/uploads.py` `post_upload` (29-35), `UploadIn` (23-26).
Note: there is **no rate limit** on this route.

**4. Cheap checks.** `ingest/service.py` `handle_upload` (50-54), then
`ingest/checks.py` `decode_upload` (37-56). Size, strict base64, `%PDF-` or valid
UTF-8 with no NUL byte. `safe_filename` (29-34) keeps a safe display name.
- Fails: 400 with `E_FILE_TOO_LARGE`, `E_FILE_TYPE` or `E_INVALID`. Nothing is stored
  and the worker is never called. The backend never parses the PDF.

**5. OBO token.** Line 58, `mint_upload_token` (`tokens.py` 107-111). **OBO** means
"on behalf of". It binds the student to the SHA-256 of these exact bytes, for 5
minutes, once.

**6. Pending row.** Lines 60-64, role `ingest_writer`. Owner is written as
`app.current_student()` inside SQL; RLS `ingest_uploads_ins` checks it again. The
topic list is read here.
- A filename that starts with `(` passes `safe_filename` but fails the table CHECK
  (`001_schema.sql` 117). The result is a 500 `E_INTERNAL`.

**7. Hand-off.** Line 67, outside any transaction. `worker_client.extract` (35-57)
POSTs the raw bytes to `http://qllm-worker:8001/v1/extract` with a 240 s timeout.
There are no credentials on this call.

**8. Worker endpoint.** `qllm_worker/server.py` `extract_endpoint` (56-70). Stops
reading past 2 MB (413). `worker.extract` (32-59).

**9. Text extraction.** `text_extract.py`.
- `_pdf_text` (76-93): refuses encrypted, zero-page, over 20 pages.
- `_page_text` (132-153) and `_visible` (113-129): keeps a character only if it is
  visibly drawn (not invisible mode, not under 10 percent opacity, not under 4 pt, on
  the page, contrasting with what is behind it, not painted over).
- `clean` (162-179): removes zero-width and control characters; at most 20000
  characters.
- No text left: `E_FILE_EMPTY`.

**10. Quarantined model.** `model_inference.py`.
- `sanitize_text` (108-111): first 6000 characters; `<` and `>` replaced.
- `_Engine.run` (173-220): course code and hours are generated under a token-by-token
  pattern (181-207); each topic is a Yes/No comparison (209-217); confidence is
  computed, not generated (218-219).
- Dead end or token budget: `E_SCHEMA`.

**11. Validate, twice.** `validate_extraction` in the worker (`worker.py` 56-59), then
again in the backend (`worker_client.py` 49-57). The backend also demands that the
reply has exactly one key, `extraction`. Anything else: `E_SCHEMA`.

**12. Store.** `service.py` 69-78.
- `verify_upload_token` (`tokens.py` 114-137) returns the owner. The connection uses
  **that** owner.
- INSERT into `syllabi` with `app.current_student()`. The trigger `check_topics`
  (`001_schema.sql` 135-144) refuses unknown topic IDs. Status becomes `parsed`.

**13. Failure path.** Lines 82-84: status `failed`, and the response is still **201**
with a `code`. The upload page checks only the HTTP status (`uploads.tsx` 37), so it
shows "Uploaded." for a failed parse. The table below shows `failed`.

**14. Index.** `on_parsed` calls `_index` (45-47), then `index_new_syllabus`
(`indexer/runtime.py` 19-25), then `index_syllabus` (`indexer.py` 80-84).
- Role `indexer`. Old chunks for this ID are deleted first.
- The chunk text is **our own sentence** built from the validated fields:

```python
return (f"Uploaded external syllabus {course_code}, {credit_hours:g} credit "
        f"hours. Topics covered: {topics}. Match confidence {confidence:.2f}.")
```

(`syllabus_text`, lines 43-46, shown here re-wrapped.) The raw file and its text are
never stored. `source='syllabus'` and the owner come from the table the row was read
from.
- Failure: logged only. `make index` repairs it.

## 9. Email via MCP

**MCP** (Model Context Protocol) is a standard way to offer tools to AI systems. Here
it is JSON-RPC over HTTPS with one tool.

```
model   guard           dispatch             mail-mcp            D4    Mailpit
  | send_notification{template_id, reference_id}
  |------>| earned? else E_DENIED
  |       |------------->| owns reference?
  |       |              | mint HMAC capability
  |       |              |== mTLS ==> initialize, tools/list
  |       |              |            definition hash == pin?
  |       |              |== tools/call ----->| verify HMAC, jti
  |       |              |                    | email of sub --->|
  |       |              |                    | fixed template ------->|
  |       |              |<------ {status: sent} ------------------------|
```

**1. Schema.** `SendNotificationArgs` (`tools.py` 76-78): a template from a list of
four, and a reference (`section ID` or `P<number>`). **No recipient field and no text
field exist.**

**2. Guard.** `guard.py` 108-113. The pair must be in `state.earned`, which is filled
only from successful typed results (44-62). In a tainted turn only petition templates
are allowed. Refusal: `E_DENIED`.

**3. Dispatch.** `_t_send_notification` (179-193). Kill switch already checked.
- Ownership check: for `P...` the petition must be visible under RLS (183-184).
- For a section ID the code only checks that the **section exists** (186); `sections`
  has no RLS. The guard's "earned" rule is what limits section emails.
- Not found: `E_NOT_FOUND`.

**4. HMAC capability.** `security/mcp_cap.py` `mint` (33-38): `template_id`,
`reference_id`, `sub`, `aud='mail-mcp'`, `exp` +60 s, `jti`. Signed with
`MCP_HMAC_KEY`.

**5. Client.** `dispatch/mcp_client.py`.
- `from_env` (64-67): TLS context with the CA and the client certificate.
- `_open` (93-103): initialize, list tools. Exactly one tool whose definition hashes
  to `FROZEN_DEFINITION_SHA256` (line 30), or `MailError`. This stops a changed
  server from quietly adding, for example, a `bcc` field.
- `send` (105-127): any transport problem drops the session and raises `MailError`,
  which dispatch turns into `E_UPSTREAM` (100-101).

**6. Server.** `mail_mcp/server.py` `handle_send` (151-191).

| Lines | Step | Refusal |
|---|---|---|
| 166-169 | exact argument set, known template | `E_INVALID` |
| 170-173 | template fits reference kind | `E_INVALID` |
| 174-178 | `capability.verify` | `E_TOKEN` |
| 179-185 | recipient lookup, shape check | `E_UPSTREAM`, `E_NOT_FOUND` |
| 186-190 | SMTP to Mailpit | `E_UPSTREAM` |

- `capability.verify` (`capability.py` 87-132): HMAC compared in constant time, exact
  claim set, audience, expiry, binding to this template and reference, single use.
- `lookup_recipient` (129-138): role `mail_reader`, which can read only
  `student_id` and `email`, only for `sub` (`006_ops.sql` 56-58).

**7. Back.** `NotificationSent`; `learn` removes the earned pair, so one action gives
one email (`guard.py` 47-49).

## 10. Catalog change by two admins

```
admin1 (ADM001)                         admin2 (ADM002)
  | upload JSON                            |
  | POST .../requests                      |
  |   validate -> audit 'pending'          |
  |   INSERT request (catalog_admin)       |
  |                                        | POST .../{id}/approve
  | (own approve -> 403 E_DENIED)          |   lock row, pending?
  |                                        |   proposer != approver
  |                                        |   audit 'applied'
  |                                        |   _apply: upsert courses,
  |                                        |   replace prereqs, sections
  |                                        |   reindex catalog (D3)
```

**1. Upload.** `pages/admin/index.tsx` `onFile` (19-36). At most 1 MB, must parse as
JSON. Sends `{catalog}`.

**2. Route.** `routes.ts` 42-43, role `admin`; `portal.py` `catalog_propose` (96-98)
with `require_admin`, which needs `mfa` in `amr`.

**3. Validate.** `cms/service.py` `validate` (77-91) with `CatalogIn` (50-52): strict,
at most 500 courses and 2000 sections; section ID starts with its course code; no
self-prerequisite; no duplicate courses. Fails: `E_INVALID`.

**4. Store.** `propose` (94-104): audit row (phase `admin`, verdict `pending`), then
INSERT as `catalog_admin`. The catalog is untouched.

**5. Decide.** `pages/admin/index.tsx` `decide` (38-46), `portal.py` `catalog_decide`
(101-104), `service.decide` (107-138).
- `SELECT ... FOR UPDATE` (112): two approvals cannot both apply.
- Missing: 404. Not pending: 409 `E_INVALID`.
- Same admin: an audit row `denied:E_DENIED`, then 403 (117-120). The table CHECK
  `approved_by <> proposed_by` (`001_schema.sql` 56) is the second lock.
- Audit row (121-123), then `_apply` (141-153) and mark `applied`, all in one
  transaction.

**6. Apply.** Insert or update courses and sections. Never deletes a course or section.
But for every course in the file it **deletes all prerequisites** and re-inserts the
listed ones (146-149). The schema default is an empty list (line 40), so a course
uploaded without `prerequisites` loses them.

**7. Reindex.** After commit, `_reindex_catalog` (156-159). Failure is logged only.

**Failure detail.** The audit row says `applied` before `_apply` runs. If `_apply`
then fails (unknown prerequisite code, capacity below seats taken), the data rolls
back and the client gets 500, but the audit row remains.

**UI detail.** The page hides buttons with `r.requested_by !== session?.user`
(line 78). `requested_by` is `ADM001`; `session.user` is `Admin 1 (ADM001)`. They
never match, so the proposer sees the buttons too. The backend still refuses.

## 11. Kill switch

```
admin page -> POST /v1/admin/kill-switch {on:true}
                audit 'admin' first
                UPDATE system_flags (flag_admin)

later, any side-effect tool:
   dispatch.run -> is_on() (dispatch_rw)
      true | row missing | not boolean | DB error  -> E_KILL_SWITCH
```

**1. UI.** `pages/admin/kill-switch.tsx` `set` (18-27). A browser confirm dialog is
shown only when resuming.

**2. Route.** `routes.ts` 47-48; `portal.py` `kill_set` (116-118); `KillIn` is a strict
boolean; `require_admin`. One admin is enough.

**3. Set.** `dispatch/killswitch.py` `set_state` (59-69). Audit **first** (62-63). If
the audit fails, the flag does not change. Then UPDATE as `flag_admin`.

**4. Read by dispatch.** `is_on` (29-38), a fresh database read on every side-effect
call. No cache, so the effect is immediate.

```python
except Exception:
    log.exception("kill switch unreadable: treating as ON")
    return True
if row is None or not isinstance(row[0], bool):
    return True
return row[0]
```

**5. What it stops.** The four side-effect tools: register, drop, petition, email.

**6. What it does not stop.** Reading tools, chat, syllabus uploads, advisor
decisions, catalog changes, memory, ledger and audit writes. The control is about the
**agent's** actions. The page text "every database write" is wider than the code.

**7. Admin view.** `state` (46-56) reads as `flag_admin`. Unreadable shows as ON.

## 12. Audit write and verify

```
writer.record --INSERT (audit_append)--> trigger audit_chain
                                           lock
                                           prev_hash := last hash
                                           hash := sha256(all fields + prev)
verify CLI --SELECT (audit_reader)--> recompute every hash, check links
admin page --SELECT newest 200-----> escaped text + in-memory alerts
```

A **hash chain** stores in each row the hash of the row before. Changing an old row
breaks the link.

```
row 1: prev = 000...0   hash = H(row1, 000...0)
row 2: prev = hash1     hash = H(row2, hash1)
row 3: prev = hash2     hash = H(row3, hash2)
```

### Write

**1.** A caller builds an `AuditEvent` (`contracts/audit.py` 19-29): phase, user,
agent session, capability ID, tool, arguments, verdict, approver.

**2.** `audit/writer.py` `record` (37-49). Arguments over 4000 characters are replaced
by a prefix (30-34). Role `audit_append`. `prev_hash` and `hash` are sent as empty
strings.

**3.** Trigger `audit_chain` (`001_schema.sql` 196-206, `SECURITY DEFINER` by
`003_roles_rls.sql` 63): takes a transaction lock, reads the last hash, sets `ts`,
computes `hash` from `audit_payload` (209-216). The app cannot choose these values.

**4.** UPDATE, DELETE and TRUNCATE are refused by triggers (220-225). `audit_append`
has no such grant anyway.

**5.** `detector.observe(event)` (`writer.py` 49) feeds alerts.

**6.** Failure: `AuditUnavailable`. The guard then denies the call.

### Alerts

`audit/alerts.py` `observe` (57-78): 5 blocked verdicts by one user, or 20 overall, in
60 s. Output: a JSON log line and an in-memory list. Nothing is stopped automatically.

`is_blocked` (33-34) matches `denied...` or a verdict **ending** in a listed code.
Dispatch writes forged tokens as `E_TOKEN:signature`, `E_TOKEN:replay` and so on.
Those end in the reason, so they are **not counted**.

### Verify

`docker compose exec backend python -m app.audit verify`
(`audit/__main__.py` 10-19). `load_rows` (`verify.py` 65-67) reads as `audit_reader`.
`verify_rows` (45-58) walks rows by `id`, checks each `prev_hash`, recomputes each
hash with `row_hash` (`contracts/audit.py` 32-43). Exit 0 intact, 1 broken with the
first bad ID, 2 wrong usage. Nothing runs it automatically.

Two limits to know:
- Deleting the **newest** rows leaves a shorter but valid chain. Only an outside copy
  of the last hash would show it.
- (reproduced, see the database chapter) The `id` is assigned before the trigger takes
  its lock. Concurrent inserts can chain in the opposite order to their IDs, and the
  verifier reports a false break.

### View

`portal.py` `audit_view` (121-125) maps `verdict` to the row's **phase** and `code` to
the database **verdict**. The page counts "Allowed" as `code === "OK"`
(`pages/admin/audit.tsx` 26-27), so `allowed`, `applied` and `approved` rows are shown
as "Blocked". Arguments are shown as escaped text (49).

## 13. Spend ledger

```
llm.complete (live only)
  model priced?            no  -> E_BUDGET
  ledger.authorize         ceiling 0 | DB unreadable | over a budget -> E_BUDGET
  provider call            error -> E_UPSTREAM
  ledger.record            one append-only row in llm_usage
```

**1. Pin.** `llm/__init__.py` 193-194. The model must be a key of `PRICES_PER_MTOK`
(`limits/ledger.py` 29-38).

**2. Authorize.** `ledger.authorize` (83-106), role `spend_ledger`.
- Config from env (63-71): bucket (`dev`, `verify`, `demo`, `e2e`, `eval`) and
  `LLM_SPEND_CEILING_USD`, default **0**, which refuses everything.
- Worst case = estimated prompt tokens (about characters / 3) plus 1024 output tokens,
  at list price (88).
- Refuses if: bucket total + worst case > ceiling; student tokens today > 200000;
  session tokens > 40000; or the query fails.

**3. Call.** 197-208. 30 s timeout, one retry. Errors are logged by class and code
only, never with prompt text.

**4. Record.** 216-217, `record` (108-116). Charged at the pinned model's price. If
the provider served a different model name, a warning is logged (210-214).

**5. Table.** `006_ops.sql` 30-52: `spend_ledger` has SELECT and INSERT only, and
triggers refuse changes.

Limits to know: authorize and record are separate transactions with no lock, so
parallel requests can each pass and together overshoot (inferred from the code). A
call that fails after the provider has billed it is not recorded. The provider's own
hard limit is the outer protection.

## 14. CI on a push

**CI** (continuous integration) is a set of automatic checks that run on GitHub.

```
push to main / pull request
   |
   +-- unit   worker-unit   mail-mcp-unit   db-smoke   verify
   +-- pins   secrets       pip-audit x5    frontend   modelscan
   +-- images x4 ------------------------> aibom-licences
                                             (needs images)
```

`.github/workflows/ci.yml`. Triggers lines 12-15. Token is read-only (17-18). A newer
push cancels the old run (20-22). `LLM_MODE: stub` (24-25), so no money is spent.

| Job (lines) | What runs | Fails when |
|---|---|---|
| `unit` (28-40) | hash-locked install, embed model, pytest | a test fails |
| `worker-unit` (42-53) | worker tests | a test fails |
| `mail-mcp-unit` (55-65) | mail tests | a test fails |
| `pins` (67-73) | `scripts/check_pins.py` | something unpinned |
| `verify` (75-96) | VT suite on real Postgres | a VT fails |
| `images` (98-125) | build, Trivy scan, SBOM | fixable HIGH or CRITICAL |
| `aibom-licences` (127-139) | AI-BOM, licence gate | licence not allowed |
| `modelscan` (141-158) | scan the embedding model | exit not 0 or 3 |
| `db-smoke` (160-168) | `smoke.sql`, `rls.sql` | a check fails |
| `frontend` (170-184) | `npm ci`, typecheck, build, audit | any step fails |
| `pip-audit` (186-202) | one job per lock file | known vulnerability |
| `secrets` (204-214) | gitleaks over history | secret found |

- An **SBOM** (software bill of materials) lists every component in a build.
- Actions are pinned to 40-character commit IDs. Checkout does not keep credentials.

**What a red run actually does.** It marks the commit as failed. On 2026-12-08 the
GitHub API reported that `main` has **no branch protection** and no rulesets. So a
failing check does not technically block a push or a merge. The "merge blocked"
wording is a team rule, not an enforced one.

`check_pins.py` has a gap: it splits lock files only at lines that look like
`name==` (line 53). A line such as `name>=1.0` is absorbed into the block above and
not reported.

## Check yourself

1. **Where does `student_id` for a registration come from?** From the login JWT `sub`,
   copied into the capability's `sub` by the guard, then set as
   `app.current_student_id` by dispatch. Never from the model or the request body.
2. **The model proposes a drop and the student ignores the card. What happens?**
   Nothing. The pending record expires after 300 s.
3. **The audit database is down. Can a registration still happen?** No. The proposal
   row fails, so the guard returns `E_INTERNAL` and mints nothing usable by the loop.
4. **A parse fails. What HTTP status does the upload return?** 201, with status
   `failed` and a code.
5. **Why does dispatch re-check things the guard already checked?** So that one bug in
   the guard, or a direct call that skips it, cannot execute anything.
6. **After an advisor approves a petition, is the student enrolled?** No. They must
   register; the SQL function then skips the one rule that petition waives.
