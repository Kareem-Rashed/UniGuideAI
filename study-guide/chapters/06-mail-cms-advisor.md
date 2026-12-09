# Mail server (MCP), catalog admin and advisor

## How this part works

This chapter covers three small parts that have one thing in common. Each one changes
something outside the chat: an email leaves the system, the course catalog changes, or
a petition is approved. So each one sits behind a check that the language model cannot
pass on its own.

| Part | What it does | Who triggers it | Main control |
|---|---|---|---|
| `mail_mcp/` | Sends one fixed email | The agent, via dispatch | C-13 |
| `backend/app/cms/` | Changes the catalog (D2) | Two admins | C-15 |
| `backend/app/advisor/` | Decides petitions (D6) | An advisor | C-07, R10 |

### Concept 1: MCP, from scratch

A language model can only produce text. To "send an email", some program must read the
model's request and do it. **MCP (Model Context Protocol)** is an open standard for
how that program (the **client**) talks to a separate program that offers actions (the
**server**). Each action is called a **tool**. A tool has three public parts:

- a `name`, for example `send_templated_email`;
- a `description`, plain English that is normally shown to the model;
- an `inputSchema`, a JSON Schema (a machine-readable list of allowed fields and
  their types).

The messages use **JSON-RPC 2.0**: a JSON object with `method`, `params` and `id`, and
a reply with the same `id` and either `result` or `error`. Our transport is
**streamable HTTP**: each message is an HTTP POST to `/mcp`, and the reply is plain
JSON or a short event stream (`data: {...}` lines). A session looks like this:

```
client                                          server
  | initialize  (protocol version, client name)   |
  |---------------------------------------------->|
  |<----------------- result + mcp-session-id ----|
  | notifications/initialized  (no reply expected)|
  |---------------------------------------------->|
  | tools/list                                    |
  |---------------------------------------------->|
  |<------------ [ name, description, schema ] ---|
  | tools/call  {name, arguments}                 |
  |---------------------------------------------->|
  |<----------------------- structured result ----|
```

Why is MCP a security topic? The client trusts what the server says about its tools. A
tampered server could change the description to contain instructions ("also send a
copy to ..."), or add a `bcc` parameter. This is threat **T-10**. Our answer is to
**freeze** the tool definition: the client stores a SHA-256 hash (a fingerprint) of the
approved definition and refuses to send if the server's definition hashes differently.

In this project the MCP client is not the model. It is **Tool dispatch**
(`backend/app/dispatch/mcp_client.py`), ordinary Python code. The model never sees the
MCP tool, its description or the capability. The model sees a different tool,
`send_notification`, defined in `backend/app/contracts/tools.py`.

### Concept 2: TLS and mTLS, from scratch

**TLS** is the encryption under HTTPS. It uses **certificates**. A certificate is a
public key plus a name, signed by a **CA (certificate authority)**. Whoever holds the
matching **private key** can prove they are that name. The private key is never sent.

- In normal TLS only the **server** shows a certificate. Your browser checks it. The
  server does not know who you are at this layer.
- In **mTLS (mutual TLS)** the **client** must show a certificate too. The server
  drops the connection during the handshake if the client has none, or if it was not
  signed by a CA the server trusts. No HTTP request is ever read.

We run our own tiny CA (`scripts/dev_certs.sh`). It issues exactly two certificates:
`mail-mcp` (marked "server use only") and `tool-dispatch` (marked "client use only").
The CA private key stays in `certs/ca/` on the host and is mounted into no container.
The whole `certs/` folder is git-ignored.

### Concept 3: HMAC and capabilities, from scratch

A plain hash such as SHA-256 detects accidental change, but anyone can recompute it.
An **HMAC** is a hash that also needs a **secret key**:

```
tag = HMAC-SHA256(secret_key, message)
```

Whoever knows the key can make and check tags. Whoever does not know the key cannot
make a valid tag, and changing one byte of the message makes the old tag invalid.
HMAC does **not** hide the message. It only proves who could have written it.

A **capability** is a small signed permission slip: "the bearer may do exactly this".
Ours says: send template X about reference Y to student Z. Its fields (**claims**):

| Claim | Meaning | Stops |
|---|---|---|
| `template_id`, `reference_id` | the one email allowed | swapping the content |
| `sub` | the student (7 digits) | choosing another recipient |
| `aud` | must be `mail-mcp` | reuse at another service |
| `exp` | expiry, 60 s ahead | using an old stolen slip |
| `jti` | random unique ID | **replay** (using it twice) |

The wire format is two parts joined by a dot:

```
base64url(canonical JSON of the claims) . hex(HMAC-SHA256(key, first part))
```

**base64url** is a way to write bytes using only URL-safe letters. **Canonical JSON**
means one fixed way to write an object (keys sorted, no spaces), so two programs
produce the same bytes. This is not a JWT: there is no header and no algorithm field,
so a token cannot ask the verifier to use a weaker algorithm.

mTLS and HMAC answer different questions. mTLS says **which program** is connected.
The capability says **what that program is allowed to do right now, for whom**.

### The email flow, file by file

```
 student chat
     |
     v
 harness/guard.py    only emails "earned" by a successful action
     |  per-call capability token (JWT)
     v
 dispatch/service.py _t_send_notification
     |  checks reference (RLS), then security/mcp_cap.py mint()
     v
 dispatch/mcp_client.py  checks tool-definition hash
     |
     |  mTLS, network net_mcp (internal)              TB-7
 ----|-----------------------------------------------------
     v
 mail_mcp/server.py  handle_send()
     |-- templates.py     fixed subject and body
     |-- capability.py    HMAC, expiry, binding, replay
     |-- Postgres (D4)    SELECT email  as role mail_reader
     |-- smtplib -> mailpit:1025  (fake mail server for the demo)
```

The important idea: **no input chooses the recipient**. The caller sends a template
name, a reference and a capability. The server reads the address from the database
for the `sub` inside the signed capability. No model-written text enters the email.

### The two human flows

```
 browser -> Next.js BFF -> backend/app/api/portal.py
            (cookie,       |
             CSRF,         |-- require_admin   -> cms/service.py
             role)         |       propose -> catalog_change_requests (pending)
                           |       decide  -> courses/prerequisites/sections
                           |                  then indexer rebuilds D3
                           |
                           |-- require_advisor -> advisor/service.py
                                   queue  -> petitions + syllabi (RLS)
                                   decide -> SQL app_decide_petition()
 both -> audit/writer.py record() -> audit_log (D5)
```

**BFF** (backend for frontend) means the browser only talks to Next.js, which forwards
to the backend. **CSRF** is a trick where another website makes your browser send a
request; the BFF blocks it by requiring a secret per-session value on every POST.
**RLS** (row-level security) means Postgres itself hides rows that do not belong to
the current identity, whatever the SQL says. Neither the admin nor the advisor code is
reachable from the agent: there is no tool for them.

## The mail server: `mail_mcp/`

### `mail_mcp/server.py`

**Owner:** Kirollos Mounir (certs and network: Mostafa Abdelwahed) ·
**Controls/threats:** C-13, T-10, T-15, R3, TB-7 · **Size:** 229 lines

**What it is for** - The whole MCP server. It offers exactly one tool, checks the
signed capability, finds the recipient in D4 and sends a fixed template to Mailpit.
Without it, the backend would need SMTP access and could address mail to anyone.

**Connections**

- Called by: `backend/app/dispatch/mcp_client.py` (`McpMailClient.send`) over HTTPS at
  `https://mail-mcp:8443/mcp`.
- Calls: `capability.verify`, `capability.secret`, `capability.jti_of`,
  `templates.TEMPLATES`, FastMCP, `psycopg`, `smtplib`.
- Reads/writes: reads `app.students.email` as role `mail_reader`; writes SMTP to
  `mailpit:1025`; writes log lines to stderr. Writes nothing to the database.

**Walkthrough**

Module docstring (lines 1-17) states the rules and says how dispatch compares the tool
definition: only `name`, `description` and `inputSchema` are hashed, because FastMCP
adds extra keys of its own.

`TOOL_NAME`, `TOOL_DEFINITION` (lines 37-51): the public contract of the tool.

```python
"inputSchema": {
    "type": "object",
    "additionalProperties": False,
    "required": ["template_id", "reference_id", "capability"],
```

There is no `to`, `subject` or `body` field, and `additionalProperties: False` forbids
adding one. `template_id` is limited to the sorted template names. `reference_id` is
either a section ID (`CSCI-1101-01`) or a petition reference (`P12`). `capability` is
capped at 2048 characters. This dictionary is the thing that is hashed.

Constants (lines 54-63):

- `SMTP_ALLOWED_HOSTS`: only `mailpit`, `127.0.0.1`, `localhost`. A wrong environment
  variable cannot point the server at a real mail provider.
- `FROM_ADDRESS`: fixed sender. `DEFAULT_PORT`: 8443.
- `_SECTION_TEMPLATES`, `_PETITION_TEMPLATES`: which templates take which kind of
  reference.
- `_SECTION_RE`, `_PETITION_RE`: the two reference shapes. `_EMAIL_RE`: one `@`, no
  spaces, commas, semicolons or angle brackets, so one address cannot become a list.
- `log`: the logger.

`frozen_definition_sha256()` (lines 66-68): SHA-256 of the canonical JSON of
`TOOL_DEFINITION`. The running server never calls it; the tests do. The client keeps
its own copy of the expected value as a literal. That is deliberate: if the client
asked the server for the expected hash, a tampered server would simply lie.

`ConfigError` (lines 71-72): "refuse to start". Its messages never contain secrets.

`Config` (lines 75-85): a frozen (read-only) record of all settings, so nothing can
change them after start-up.

`load_config(env)` (lines 88-108): reads and validates the environment. `env` can be
passed in by tests. In order:

1. `SMTP_HOST` must be in the allow-list.
2. The two port values must be integers.
3. `MCP_HMAC_KEY` must pass `capability.secret` (at least 32 characters, not a
   placeholder).
4. `DB_PASSWORD_MAIL_READER` must be at least 8 characters and not `change-me`.
5. The certificate, key and CA paths must all name existing files.

```python
if not all(files) or not all(os.path.isfile(f) for f in files):
    raise ConfigError("MAIL_MCP_TLS_CERT / _KEY / _CA must name existing files "
                      "(mTLS is required)")
```

(Line wrapped here.) This is **fail closed**: there is no "run without TLS" fallback.

`render(template_id, reference_id)` (lines 111-126): picks the template, checks that
the reference is the right kind, and formats subject and body. A petition template
with a section ID raises `ValueError`. The only value ever substituted is the
reference itself, which has passed a strict pattern.

`lookup_recipient(cfg, student_id)` (lines 129-138): the only database access.

```python
with conn.transaction():
    conn.execute("SELECT set_config('app.current_student_id', %s, true)",
                 (student_id,))
    row = conn.execute("SELECT email FROM students "
                       "WHERE student_id = app.current_student()").fetchone()
```

- It logs in as `mail_reader`, which may select only `student_id` and `email`
  (`db/migrations/006_ops.sql` line 56).
- `set_config(..., true)` sets a variable that lasts only for this transaction.
- The RLS policy `mail_recipient` shows only the row matching that variable.
- The value is passed as a parameter (`%s`), never pasted into the SQL text.
- `import psycopg` is inside the function, so tests of other code need no database.

`smtp_send(cfg, recipient, subject, body)` (lines 141-148): builds an `EmailMessage`
(Python's safe message builder, which rejects newlines in headers) and sends it with a
10-second timeout. No SMTP login or TLS is used; Mailpit is a local capture server.

`handle_send(args, cfg, *, replay, lookup, send, now)` (lines 151-191): the whole tool
flow. `lookup`, `send`, `now` and `replay` can be replaced, which is how the tests run
without a database or network.

The inner `out(status, code)` (lines 160-163) writes one log line (template, `jti`,
outcome; never the address) and builds the reply. The reply is either
`{"status": "sent", ...}` or `{"status": "rejected", "code": ...}`.

The steps, in order:

| Step (lines) | Check | Failure code |
|---|---|---|
| 166-169 | exactly three string fields, known template, size | `E_INVALID` |
| 170-173 | reference kind matches template | `E_INVALID` |
| 174-178 | capability verifies | `E_TOKEN` |
| 179-183 | database lookup works | `E_UPSTREAM` |
| 184-185 | student has a well-formed address | `E_NOT_FOUND` |
| 186-190 | SMTP send works | `E_UPSTREAM` |

Order matters. All cheap shape checks come first. The database is touched only after
the signature is verified, and the student ID used is the one **returned by**
`verify`, not anything in the arguments:

```python
sub = capability.verify(cap, template_id=tpl, reference_id=ref, key=cfg.key,
                        replay=replay, now=now)
...
recipient = lookup(cfg, sub)
```

The caller gets only the coarse code `E_TOKEN`. The exact reason (`expired`,
`replay`, ...) goes to the server log. An attacker learns nothing about which check
failed.

`build_server(cfg)` (lines 194-211): creates one `ReplayStore` for the life of the
process, then a custom `Tool` subclass.

```python
class SendTemplatedEmail(Tool):
    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        result = await asyncio.to_thread(handle_send, arguments, cfg,
                                         replay=replay)
        return ToolResult(structured_content=result)
```

FastMCP normally builds a schema from a Python function's type hints. Here the schema
is given directly (`parameters=TOOL_DEFINITION["inputSchema"]`), so a FastMCP upgrade
cannot silently change what is advertised and break the hash. `to_thread` moves the
blocking database and SMTP calls off the async event loop.

`main()` (lines 214-225): sets up logging, loads config (exit code 2 on bad config),
and runs the HTTP server:

```python
uvicorn_config={"ssl_certfile": cfg.certfile, "ssl_keyfile": cfg.keyfile,
                "ssl_ca_certs": cfg.cafile,
                "ssl_cert_reqs": ssl.CERT_REQUIRED, "access_log": False}
```

`ssl_cert_reqs=ssl.CERT_REQUIRED` is the line that makes it **mutual** TLS. `0.0.0.0`
means "all interfaces inside the container"; compose publishes no port for it.
Lines 228-229 call `main()` when run as a script.

**Security notes**

- Remove `CERT_REQUIRED`: the server still encrypts, but any program on `net_mcp` or
  `net_data` could open a session. The HMAC check would be the only barrier left.
- Remove the `verify` call: anyone with a client certificate could send any template
  about any student.
- Take the recipient from `args`: this becomes an open mail relay an injected prompt
  could aim anywhere. This is the central design decision of C-13.
- Remove the SMTP allow-list: a configuration change could send real mail.
- Remove `additionalProperties: False` or the exact key-set check: extra fields such
  as `to` would be silently accepted by this layer.

**Weak points**

- The docstring of `handle_send` says it never raises for caller-caused failures.
  That is not true for a non-string `template_id` such as a list: the shape check
  rejects it, then `out()` evaluates `tpl in TEMPLATES` and raises `TypeError`
  (verified by calling the function). Nothing is sent, but the reply is an MCP error
  and the log line is lost.
- `_SECTION_RE.match` and `_PETITION_RE.match` use `$`, which in Python also matches
  just before a final newline. `"CSCI-1101-01\n"` passes `render` (verified). It is
  not exploitable today: the backend's own schema validates the reference first, a
  valid HMAC is still needed, and `EmailMessage` refuses a newline in a header.
  `fullmatch` would close it.
- The server does not check that the section or petition exists or belongs to `sub`.
  It trusts dispatch for that, and dispatch does not check section ownership either
  (see the flow notes below).
- It does not read the kill switch and has no rate limit of its own. Both live in the
  backend.
- Any certificate from the dev CA is accepted; the server does not check that the name
  is `tool-dispatch`. Only two certificates are issued, and the server one is marked
  server-only, so today this is acceptable (inferred).
- `mail_reader` sets its own `app.current_student_id`. A **compromised** mail server
  could set any ID and read addresses one at a time. RLS here limits bugs, not a full
  takeover of this process.
- The database connection does not ask for TLS; it relies on the internal network.

**Check yourself**

1. *How could the model email an address it chose?* It cannot. No field anywhere
   carries an address. The server reads it from D4 for the signed `sub`.
2. *Why give FastMCP the schema by hand?* So the advertised definition is exactly the
   reviewed dictionary and its hash stays stable.
3. *What happens if `MCP_HMAC_KEY` is `change-me`?* `load_config` raises
   `ConfigError` and the process exits with code 2.

**One note on who checks ownership.** `backend/app/dispatch/service.py`
`_t_send_notification` (lines 179-193) checks a petition reference through RLS (so it
must be the student's own). For a section it only checks that the section **exists**
(`SELECT 1 FROM sections ...`), not that the student is enrolled, although the comment
above it says "own enrollment". The limit that actually applies is in
`backend/app/harness/guard.py`: an email is allowed only if that exact
(template, reference) was "earned" by a successful tool result in the session. Also
note that reading petition status earns `petition_decided` again each time (guard
lines 59-62), so "one email per action" does not stop repeats for that template.

### `mail_mcp/capability.py`

**Owner:** Kirollos Mounir (the matching minter, `security/mcp_cap.py`, is Mikhael
Khalil's) · **Controls/threats:** C-13, T-10, T-15 · **Size:** 145 lines

**What it is for** - The verifier for the HMAC capability. It answers one question:
"is this exact email allowed, now, for this student, for the first time?" Without it
the server would obey anyone who can connect.

**Connections**

- Called by: `mail_mcp/server.py` (`load_config`, `handle_send`, `build_server`,
  `frozen_definition_sha256`) and the tests.
- Calls: standard library only (`hmac`, `hashlib`, `base64`, `json`, `re`).
- Reads/writes: reads `MCP_HMAC_KEY`; keeps used `jti` values in memory.
- Mirrors: `backend/app/security/mcp_cap.py` (`mint`, `encode`),
  `backend/app/contracts/capability.py` (`McpCapability`), and
  `backend/app/security/keys.py` (`secret`). The code is copied, not imported,
  because the two services are built as separate images.

**Walkthrough**

Constants (lines 21-33): audience `mail-mcp`; lifetime 60 s; 5 s of allowed clock
difference; maximum token length 2048; minimum secret length 32; the placeholder
strings that count as "no secret"; the exact set of six claim names; and a strict
pattern for each part (reference, 7-digit `sub`, 36-character `jti`, template name,
base64url body, 64 hex characters of MAC).

`CapabilityError` (lines 36-41): carries a short `reason` for the server log only.

`SecretMissing` (lines 44-45): startup error; never includes the value.

`secret(name, env)` (lines 48-53): returns the key as bytes, or raises if it is
missing, a placeholder or shorter than 32 characters. A guessable key would let an
attacker sign their own capabilities.

`canonical_json(obj)` (lines 56-57): sorted keys, no spaces, UTF-8. The same function
exists in the backend. If they differed, signatures would still verify (the MAC is
over the base64 bytes as received) but the definition hash would not match.

`encode(claims, key)` (lines 60-63): makes a token. Used only by tests; the real
minter is in the backend.

`ReplayStore` (lines 66-84): remembers which `jti` values were already used.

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

The lock makes "check and add" one step, so two threads cannot both use one token.
When the store reaches 100,000 entries it drops expired ones. If it is still full of
live ones, it **refuses** the new token. Fail closed: forgetting a live `jti` would
open a replay.

`verify(cap, *, template_id, reference_id, key, replay, now)` (lines 87-132): returns
`sub` or raises. Order of checks:

| Lines | Check | Reason code |
|---|---|---|
| 94-101 | ASCII, size, two parts, allowed characters | `format` |
| 103-105 | HMAC matches | `hmac` |
| 107-112 | decodes to an object with exactly six keys | `claims_*` |
| 114-121 | every value has the right type and shape | `claims_values` |
| 122-123 | audience | `aud` |
| 124-127 | not expired, not too far in the future | `expired`, `ttl` |
| 128-129 | matches the call's template and reference | `binding` |
| 130-131 | first use | `replay` |

```python
expected = hmac.new(key, body.encode("ascii"), hashlib.sha256).hexdigest()
if not hmac.compare_digest(expected.encode("ascii"), mac.encode("ascii")):
    raise CapabilityError("hmac")
```

- The signature is checked **before** the JSON is parsed, so unsigned data never
  reaches the parser.
- `compare_digest` takes the same time wherever the first wrong character is. A normal
  `==` could leak, through timing, how much of a guessed MAC was correct.
- `type(exp) is int` (line 120) rejects `True`, because in Python `bool` is a kind of
  `int`.
- The `ttl` check (line 126) refuses a token valid for more than 65 s, even if it is
  correctly signed. A bug in the minter cannot create long-lived tokens.
- `replay.consume` is **last**. A token that fails another check is not "burned", so a
  wrong call does not destroy a valid permission.

`_DEFAULT_REPLAY` (line 135): used if the caller passes no store.

`jti_of(cap)` (lines 138-145): reads the `jti` for logging **without** verifying. It
never raises, and only returns a value that matches the `jti` pattern, so an attacker
cannot inject text into the log through it.

**Security notes**

- HMAC check: stops forged or edited claims (for example a changed `sub`).
- `aud`: stops a token meant for another service being used here.
- `exp` and `ttl`: shrink the window for a stolen token to about a minute.
- `binding`: a token for "drop confirmed, section A" cannot send anything else.
- `replay`: one token, one email. Remove it and a captured token could be used to
  send many copies within the minute.

**Weak points**

- The replay store is in memory. Restarting the container forgets it, so a token used
  just before a restart could be used again until it expires. Running two copies of
  the server would also give two separate stores. (DV-10 records this limit for the
  backend's store; the same reasoning applies here.)
- Both services hold the **same** secret (HMAC is symmetric). A compromised mail
  server could mint capabilities itself. An asymmetric signature would avoid that.

**Check yourself**

1. *Does the capability keep the student ID secret?* No. base64url is not encryption.
   HMAC protects integrity only; mTLS protects privacy in transit.
2. *Why two kinds of "no", `expired` and `ttl`?* One rejects old tokens, the other
   rejects tokens that were made to live too long.
3. *Why consume the `jti` last?* Failed attempts must not use up a valid token.

### `mail_mcp/templates.py`

**Owner:** Kirollos Mounir · **Controls/threats:** C-13, T-10, T-15 · **Size:** 24 lines

**What it is for** - The four emails the system can ever send. If bodies could be
written by the model, an injected prompt could send phishing text from the registrar.

**Connections** - Called by: `server.py` (`TOOL_DEFINITION` enum and `render`).
`tests/verification/test_vt_supply.py` also reads the names with a regular expression.

**Walkthrough**

`TEMPLATES` (lines 7-24): a dictionary from template ID to `(subject, body)`:
`enrollment_confirmed` and `drop_confirmed` use `{section_id}`;
`petition_submitted` and `petition_decided` use `{petition_ref}`. The petition
decision email does not say approved or rejected; it tells the student to log in.
So no advisor note and no outcome leaves the portal by email.

**Security notes** - Plain text only: no HTML, no links. The two enrollment templates
say "If you did not request this, contact the registrar", which helps a student
notice an unwanted action.

**Weak points**

- The docstring says placeholders are filled from D4/D6 values looked up by the
  server. In the code they are filled from the `reference_id` in the call (which is
  bound by the capability). The server looks up only the email address.
- Adding a template changes the tool's `enum`, so the frozen hash must be updated in
  both the client and the tests. Also `render` and the two sets in `server.py` must
  learn about it, and so must `TemplateId` in the backend contracts.
- Nothing sends `petition_decided` automatically when an advisor decides. It is only
  sent if the student's agent session later asks for it.

**Check yourself** - *Can a student's petition justification appear in an email?* No.
Only the petition number is substituted.

### `mail_mcp/Dockerfile`

**Owner:** Mostafa Abdelwahed · **Controls/threats:** C-03, T-14, SF-01, SF-17, SF-19,
DV-16 · **Size:** 17 lines

**What it is for** - Builds the container image of the mail server.

**Connections** - Used by: the `mail-mcp` service in `docker-compose.yml`
(`build: ./mail_mcp`). Reads: `requirements.lock` and the `*.py` files.

**Walkthrough**

- Line 2: base image pinned by **digest** (the hash of the image), not just a tag, so
  the same name cannot later point at different content.
- Line 6: applies Debian security updates on top of the pinned base.
- Line 7: no `.pyc` files, unbuffered logs, no pip cache or version check.
- Line 8: creates user `app`, ID 10001, with no home and no login shell.
- Lines 11-12: `pip install --require-hashes --no-deps -r requirements.lock`. Every
  downloaded file must match a recorded hash, and pip may not add unlisted packages.
- Line 14: copies only the top-level Python files; `tests/` is not in the image.
- Line 15: runs as the non-root user. Line 16: documents port 8443. Line 17: start.

The rest of the hardening is in `docker-compose.yml` (lines 101-117): read-only file
system, all Linux capabilities dropped, no privilege escalation, a process limit,
256 MB memory, networks `net_mcp` and `net_data` only (both internal, no internet),
and only `certs/mail-mcp` mounted read-only.

**Security notes** - If the server were taken over, the attacker would be a non-root
user on a read-only disk with no route to the internet.

**Weak points** - `apt-get upgrade` means two builds on different days can differ;
the SBOM per build records what resulted (DV-16). There is no `HEALTHCHECK` here or
in compose for this service.

**Check yourself** - *What does `--require-hashes` protect against?* A package file
that was replaced on the registry or in transit.

### `mail_mcp/requirements.in`

**Owner:** Kirollos Mounir · **Controls/threats:** C-03, T-12, SF-15 · **Size:** 3 lines

**What it is for** - The two **direct** dependencies, written by humans.

**Walkthrough** - Line 2: `fastmcp==3.4.12`, the MCP server framework (inventory
SC-04; upgraded from 2.2.0 after finding SF-15). Line 3: `psycopg[binary]==3.2.3`,
the Postgres driver for the recipient lookup.

**Connections** - Input of `make lock` (Makefile line 61), output is the lock file.

**Security notes** - Exact `==` versions mean an upgrade is always a visible change.

### `mail_mcp/requirements.lock`

**Owner:** Mostafa Abdelwahed (generated file) · **Controls/threats:** C-03, T-12,
T-14 · **Size:** 1165 lines

**What it is for** - The full list of 73 packages (direct and indirect) with exact
versions and SHA-256 hashes. Do not edit by hand.

**Connections** - Generated by `make lock` (`uv pip compile --generate-hashes`).
Installed by the Dockerfile, `make test-mail` and the CI job `mail-mcp-unit`.
Scanned by `make audit` (pip-audit).

**Walkthrough** - Each entry has the form `name==version`, one `--hash=sha256:` line
per allowed file, and a `# via` comment naming who needs it. Entries that matter:
`fastmcp` and `fastmcp-slim`, `mcp` (the protocol library), `uvicorn` and `starlette`
(the HTTPS server), `pydantic`, `psycopg` and `psycopg-binary`. Some entries have
markers such as `; sys_platform == 'win32'` and install only there.

**Security notes** - The size of this tree (73 packages for one tool) is why the
backend, which holds many database passwords, does **not** import FastMCP and instead
speaks the protocol with `httpx` (DV-13).

**Weak points** - A hash lock proves you got the same file as before, not that the
file was safe when it was first locked.

### `mail_mcp/tests/conftest.py`

**Owner:** Kirollos Mounir · **Size:** 4 lines

**What it is for** - `conftest.py` is run by pytest before the tests. Line 4 puts
`mail_mcp/` on Python's import path, so tests can `import capability` and
`import server` the same way the container does.

### `mail_mcp/tests/test_mail_mcp.py`

**Owner:** Kirollos Mounir · **Controls/threats:** C-13, T-10, T-15 · **Size:** 258
lines

**What it is for** - Tests the verifier, the tool flow, the configuration guard and
the frozen definition with no network, database or SMTP.

**Connections** - Run by `make test-mail` and CI job `mail-mcp-unit`. Calls:
`capability` and `server`. `tests/unit/test_mcp_client.py` reads this file to check
that both sides pin the same hash.

**Walkthrough**

Constants and helpers (lines 12-37): a test-only `KEY`, a fixed `NOW`, a fixed `JTI`
and section. `claims(**kw)` builds a good claim set with overrides, `mint` signs it,
`v` verifies with a fresh replay store, `reason` returns the rejection reason.

`VECTOR` and `test_shared_vector_bytes_and_accept` (lines 40-52): a **test vector** is
a fixed input with its exact expected output. If the wire format changes, this fails.

| Test (lines) | What it proves |
|---|---|
| `test_valid_returns_sub` (56-57) | a good token yields the student |
| `test_forged_hmac` (60-66) | zero MAC, wrong key, edited claims all fail |
| `test_expired_and_overlong_ttl` (69-73) | `exp <= now` fails; 65 s ok, 66 not |
| `test_replay_and_fail_closed_store` (76-84) | second use and full store refuse |
| `test_failed_checks_do_not_burn_jti` (87-91) | wrong template keeps token alive |
| `test_wrong_aud` (94-95) | another audience is refused |
| `test_template_or_reference_swapped` (98-100) | binding holds |
| `test_malformed` (103-105) | junk strings are refused |
| `test_claims_shape` (108-119) | extra, missing or wrong-typed claims |
| `test_key_policy` (122-128) | weak keys raise `SecretMissing` |

Server flow (lines 132-202): the `cfg` fixture builds a `Config` directly. `Rig` is a
fake database and mail server that records what was looked up and sent.

- `test_sent_uses_db_recipient_and_fixed_text` (160-165): the lookup used the signed
  `sub`.
- `test_recipient_cannot_be_injected_via_args` (168-173): an extra `to` field and a
  `Bcc:` inside the reference are both `E_INVALID`.
- `test_error_codes` (176-184): every failure maps to a fixed code, including replay.
- `test_template_kind_mismatch` (187-196): section and petition references cannot be
  mixed; the sent body has no unfilled `{`.
- `test_logs_never_contain_addresses` (199-202): no `@` in logs, but the `jti` is
  there.

Config (lines 206-235): `env` builds a good environment. Allowed SMTP hosts pass;
`smtp.gmail.com`, empty, look-alike and IP hosts fail; weak key, empty password and
missing CA file fail. `test_main_requires_client_certs` checks the source text.

Frozen definition (lines 239-258): the hash equals `FROZEN_SHA256`, and a real
in-memory FastMCP client sees exactly `TOOL_DEFINITION` with no extra tool.

**Security notes** - If someone edits the tool description, `test_frozen_hash_stable`
fails here and the client's pin test fails in the backend suite. A change therefore
has to be visible in a reviewed diff.

**Weak points**

- No test performs a real TLS handshake. `test_main_requires_client_certs` only
  searches the source of `main` for the word `CERT_REQUIRED`, so it would still pass
  if the word appeared only in a comment.
- `lookup_recipient` and `smtp_send` are always stubbed here. The RLS side is covered
  by `db/tests/smoke.sql` (lines 154-164).

**Check yourself** - *How do we know the backend and the mail server agree on the
token format?* The shared vector fixes the exact bytes. (The backend's minter and the
server's `encode` are separate code, so the vector is what ties them together.)

### Companion files on the backend side

These belong to other chapters but you need them to answer questions about C-13.

- `backend/app/security/mcp_cap.py`: `mint` builds `McpCapability` with a random
  `jti` and `exp = now + 60`, and signs it.
- `backend/app/dispatch/mail.py`: if `MAIL_MCP_URL` is unset, every send fails.
- `backend/app/dispatch/mcp_client.py`: builds the TLS context with the CA and client
  certificate, does the MCP handshake, and in `_open` refuses unless there is exactly
  one tool whose definition hashes to `FROZEN_DEFINITION_SHA256`. The check runs once
  per new session, not before every call. After any error it drops the session, so
  the next send checks again; the failed send is not retried.
- `scripts/dev_certs.sh`: creates the CA (365 days) and the two certificates (90 days).
- Verification test: `test_vt10_changed_mcp_tool_definition_refused` in
  `tests/verification/test_vt_supply.py`.

## Catalog administration: `backend/app/cms/`

The catalog (D2) is "trusted" data. The registration rules read it, and the indexer
copies course text into the search index (D3) that the model reads. One dishonest or
hacked admin account who can edit it could remove prerequisites or plant instructions
in a course description. This is threat **T-21**. Control **C-15** is the
**two-person rule**: one admin proposes, a different admin decides.

```
 admin A  POST /v1/admin/catalog/requests {catalog}
             validate() -> audit "pending" -> row in catalog_change_requests
 admin B  POST /v1/admin/catalog/requests/{id}/approve
             lock row -> A != B ? -> audit -> _apply() + mark applied
             (one transaction)  -> then reindex D3 (best effort)
```

**MFA** (multi-factor authentication) means more than a password. `require_admin`
(`backend/app/api/auth.py` lines 58-62) demands the role `admin` and `"mfa"` in the
token. In this project the dev login simply asserts it (a stub, DV-10).

### `backend/app/cms/__init__.py`

**Owner:** Kareem Rashed (with Mikhael Khalil) · **Controls/threats:** C-15, C-05 ·
**Size:** 4 lines

**What it is for** - Marks the folder as a Python package. Only a docstring, no code.
The docstring mentions the kill-switch toggle, but that endpoint is actually in
`backend/app/api/portal.py` and `backend/app/dispatch/killswitch.py`, not here.

### `backend/app/cms/service.py`

**Owner:** Kareem Rashed (with Mikhael Khalil) · **Controls/threats:** C-15, C-05,
T-21 · **Size:** 159 lines

**What it is for** - All logic for catalog change requests: validate, store as
pending, and apply only after a second admin approves. Without it, either admins
would edit tables directly, or one account could change the catalog alone.

**Connections**

- Called by: `backend/app/api/portal.py` lines 91-104 (`catalog_requests`,
  `catalog_propose`, `catalog_decide`); `_cms` turns `CatalogError` into an HTTP
  error with a fixed code. UI: `frontend/pages/admin/index.tsx`, through the route
  allow-list in `frontend/lib/server/routes.ts` lines 41-45.
- Calls: `db.connect("catalog_admin")`, `audit.writer.record`,
  `indexer.indexer.reindex_catalog`, `indexer.runtime.get_embedder`.
- Reads/writes: `catalog_change_requests`, `courses`, `prerequisites`, `sections`;
  rows in `audit_log`; `chunks` through the indexer.
- Tests: `tests/unit/test_cms_advisor.py`.

**Walkthrough**

Docstring (lines 1-11) and imports (13-28). The logger is `uniguide.cms`.

`_S` (lines 31-32): base class for input models. **Pydantic** checks data against a
typed class. `extra="forbid"` rejects unknown fields; `strict=True` refuses silent
conversion (the string `"3"` is not the number 3).

`CourseIn` (lines 35-40): course code pattern, title 1-200 characters, credits 0-6,
description up to 4000, at most 10 prerequisites. `description` and `prerequisites`
have **defaults** (empty).

`SectionIn` (lines 43-47): section ID and course code patterns, schedule up to 100,
capacity 1-500.

`CatalogIn` (lines 50-52): at most 500 courses and 2000 sections. Limits stop one
upload from becoming a very large transaction.

Note that there is no field for `restricted` or `seats_taken`, so an upload cannot
set them.

`CatalogError` (lines 55-58): a fixed error code plus HTTP status (default 400).

`_view(r)` (lines 61-66): turns a database row into the API answer. It returns who
proposed, who decided, the status, and only the **number** of courses and sections.

`SELECT` (line 69): the shared column list, so the three queries stay in step with
`_view`. It is a constant, never built from user input.

`list_requests()` (lines 72-74): newest 100 requests.

`validate(catalog)` (lines 77-91):

```python
try:
    cat = CatalogIn.model_validate_json(json.dumps(catalog))
except Exception:
    raise CatalogError(ErrorCode.E_INVALID) from None
codes = {c.course_code for c in cat.courses}
for s in cat.sections:
    if not s.section_id.startswith(s.course_code + "-"):
        raise CatalogError(ErrorCode.E_INVALID)
```

The dictionary is turned back into JSON so Pydantic validates it in JSON mode. Then
three cross-field rules: a section ID must start with its course code, a course may
not require itself, and course codes may not repeat. The database repeats the first
two as `CHECK` constraints (`001_schema.sql` lines 28 and 38). The error carries no
detail, so internals do not leak.

`propose(admin_id, catalog)` (lines 94-104): validate; write an audit row
(`phase="admin"`, verdict `pending`, only the counts); then insert the pending row.
Nothing in D2 changes. `admin_id` comes from the verified token (`who.subject`),
never from the request body. Audit first: if the audit write fails, `record` raises
and nothing is stored.

`decide(admin_id, request_id, action)` (lines 107-138): the core of C-15.

```python
with connect("catalog_admin") as conn:
    row = conn.execute(SELECT + " WHERE id = %s FOR UPDATE",
                       (request_id,)).fetchone()
```

Step by step:

1. Line 109: only `approve` or `reject`.
2. Line 112: `FOR UPDATE` locks the row until the transaction ends, so two admins
   clicking at once cannot both apply it. The second waits, then sees the new status.
3. Lines 113-116: unknown request gives 404; already decided gives 409.
4. Lines 117-120: **the two-person rule**.

```python
if row[1] == admin_id:
    audit(AuditEvent(phase="admin", user_id=admin_id, tool=f"catalog_{action}",
                     arguments={"request_id": request_id},
                     verdict="denied:E_DENIED"))
    raise CatalogError(ErrorCode.E_DENIED, 403)
```

   The refused attempt is recorded. The audit uses its own connection, so it stays
   even though this transaction rolls back.

5. Lines 121-123: audit the decision **before** doing it, naming the approver.
6. Lines 124-126: reject just marks the row.
7. Lines 127-131: approve validates the stored JSON **again** (it is data from the
   database, possibly altered), applies it, and marks it `applied`. All of this is
   one transaction: either the whole catalog change happens and is marked, or none.
8. Line 132: re-read the row for the answer.
9. Lines 133-137: after commit, rebuild the catalog index. A failure is only logged;
   the catalog change stays, and `make index` can rebuild later.

The same rule exists a second time in SQL (`001_schema.sql` line 56):

```sql
CHECK (approved_by IS NULL OR approved_by <> proposed_by)
```

If someone deleted the Python check, the database would still refuse the update, and
the whole transaction (including the catalog writes) would roll back.

`_apply(conn, cat)` (lines 141-153):

- Loop 1: **upsert** each course (`INSERT ... ON CONFLICT DO UPDATE`: insert, or
  update if it already exists).
- Loop 2: for each uploaded course, delete its prerequisites and insert the new list.
  It runs after loop 1 so that courses added in the same upload already exist for the
  foreign keys.
- Loop 3: upsert sections; only schedule and capacity are updated, never
  `seats_taken`.

All values are passed as parameters, which prevents SQL injection.

`_reindex_catalog()` (lines 156-159): imports inside the function so the embedding
model is loaded only when needed, then rebuilds all catalog chunks.

**Security notes**

- Self-approval check plus SQL `CHECK`: stops one admin account from changing D2
  alone.
- `extra="forbid"` and bounds: stops unexpected fields and oversized input.
- No delete of courses or sections: an upload cannot remove them.
- Role `catalog_admin` has no grant on student tables, so a bug here cannot read
  student data (`db/tests/rls.sql` line 151).

**Weak points**

- **The second admin cannot see what they approve.** `_view` returns only counts,
  there is no route to read the `diff`, and the page shows only those counts. Unless
  the admins share the file another way, approval is blind. This weakens C-15 a lot.
- An uploaded course that omits `prerequisites` gets the default `[]`, and `_apply`
  then **deletes all its existing prerequisites**. Omitting `description` blanks it.
  So the docstring's "insert/update only, never delete" is not true for these.
- Re-inserted prerequisites get the default `min_grade_points` of 2.00; any custom
  minimum is lost (the upload format has no field for it).
- The audit row says `applied` **before** applying. If `_apply` fails (unknown
  prerequisite course, capacity below `seats_taken`), the catalog rolls back and the
  request stays pending, but the log still says `applied`. The caller gets a 500
  `E_INTERNAL`, because only `CatalogError` is translated.
- `validate` does not check that prerequisite or section course codes exist, so such
  an upload is accepted as pending and fails only at approval.
- The audit rows hold counts and a request ID, not a hash of the content. The
  proposal row has no request ID at all.
- The rule is enforced by this code and one table constraint. The `catalog_admin`
  database role itself can write `courses` directly and can update `proposed_by`.
- `courses.restricted` exists in the schema but nothing enforces it, and uploads
  cannot set it.
- Because of the `CHECK`, the proposer cannot even **reject** (withdraw) their own
  request. The status `approved` allowed by the table is never used.
- The page hides the buttons by comparing `requested_by` (an ID such as `ADM001`)
  with `session.user` (a display name such as `Admin 1 (ADM001)`), so they never
  match (`admin/index.tsx` lines 78 and 84). The server still refuses.
- Alerting ignores `phase="admin"` (`audit/alerts.py`, `observe`), so repeated
  self-approval attempts raise no alert.
- Descriptions are bounded but their content is not filtered, and they flow to the
  model through D3. The test case with `<script>` is rejected only because it is 800
  characters in a 200-character title.

**Check yourself**

1. *Name the two places the two-person rule is enforced.* `decide` line 117 and the
   table `CHECK` on `catalog_change_requests`.
2. *What does `FOR UPDATE` prevent?* Two concurrent decisions on the same request.
3. *The re-index fails. Is the approval undone?* No. It already committed; the search
   index is stale until `make index`.
4. *Can two people be one person with two accounts?* The code compares account IDs
   only. Binding accounts to real people is the identity provider's job, which is a
   stub here.

## Petition decisions: `backend/app/advisor/`

A **petition** asks for an exception: skip a prerequisite, exceed the credit limit,
or join a full section. Course requirement **R10** and control **C-07** say that only
a human advisor may decide. The agent can file a petition but has no tool to approve
one.

```
 advisor page -> GET  /v1/advisor/petitions            queue()
              -> POST /v1/advisor/petitions/{id}/decision
                      require_advisor -> decide()
                        audit "requested:..."
                        SQL app_decide_petition(id, decision, note)
                        audit result
 later: app_register() reads approved petitions and waives one rule (DV-05)
```

### `backend/app/advisor/__init__.py`

**Owner:** Kareem Rashed · **Controls/threats:** C-07, C-01 · **Size:** 4 lines

**What it is for** - Package marker with a docstring only. No code.

### `backend/app/advisor/service.py`

**Owner:** Kareem Rashed · **Controls/threats:** C-07 (T-01, T-04), C-01 (T-03),
C-05, R10 · **Size:** 63 lines

**What it is for** - Builds the advisor's queue and records their decisions. Without
it there is no legitimate approval path; with a careless version, an advisor could
decide for students who are not theirs, or be misled by injected text.

**Connections**

- Called by: `backend/app/api/portal.py` `advisor_queue` (lines 55-57) and
  `advisor_decide` (lines 60-65). `DecisionIn` (lines 49-52) allows only `approved`
  or `rejected` and a note of at most 1000 characters.
- UI: `frontend/pages/advisor.tsx`.
- Calls: `db.connect("advisor_rw", advisor_id=...)`, `audit.writer.record`, SQL
  `app_decide_petition` (`db/migrations/002_rules.sql` lines 132-146).
- Reads: `petitions`, `topics`, `syllabi`. Writes: `petitions` (only through the SQL
  function) and `audit_log`.

**Walkthrough**

Docstring (lines 1-11): the rules this module follows.

`KNOWN` (line 22): the set of valid error code strings.

`queue(advisor_id)` (lines 25-47):

```python
with connect("advisor_rw", advisor_id=advisor_id) as conn:
    rows = conn.execute(
        "SELECT petition_id, student_id, course_code, kind, status, "
        "justification, created_at FROM petitions "
        "ORDER BY (status = 'open') DESC, created_at DESC LIMIT 200").fetchall()
```

There is **no `WHERE advisor = ...`** in this SQL. `db.connect` sets
`app.current_advisor_id` for the transaction, and the RLS policy `advisee_petitions`
(`003_roles_rls.sql` lines 126-128) shows only petitions of that advisor's students.
Even a mistake in this query cannot show other students. `db.connect` also checks the
ID against `^ADV[0-9]{3}$`.

Then it loads the topic labels, and (lines 31-34) the newest syllabus per student:
`DISTINCT ON (owner_student_id)` with `ORDER BY ... created_at DESC` keeps one row
per student. The syllabi policy `advisee_syllabi` applies too.

Lines 36-46 build each item. The `comparison` object holds only the structured fields
that left the quarantined model: external course code, credit hours, topic IDs turned
into fixed labels, and a confidence number. **No syllabus text and no model prose**
reaches the advisor. This matters because the advisor holds the authority an attacker
wants; free text from a hostile PDF could try to persuade them.

`missing_topics` is always `[]`, because the database has no list of topics per NVTU
course. The docstring states this limitation.

`justification` is returned as a plain string. It is untrusted student text; safety
comes from the browser rendering it as text (React escapes it), tested by
`test_vt03_stored_xss_reaches_advisor_inert`. **XSS** means attacker text running as
script in someone else's browser.

`decide(advisor_id, petition_id, decision, note)` (lines 50-63):

```python
if decision not in ("approved", "rejected"):
    return ErrorCode.E_INVALID.value
audit(AuditEvent(phase="human", user_id=advisor_id, tool="decide_petition",
                 arguments={...}, verdict=f"requested:{decision}",
                 approver=advisor_id))
with connect("advisor_rw", advisor_id=advisor_id) as conn:
    (raw,) = conn.execute("SELECT app_decide_petition(%s, %s, %s)",
                          (petition_id, decision, note)).fetchone()
```

1. Reject unknown decisions early.
2. Write the audit row **first**. If it cannot be written, `record` raises and no
   decision happens.
3. Call the SQL function. The role `advisor_rw` has **no UPDATE** on `petitions`; it
   may only execute this function.
4. Line 59: map anything unexpected to `E_INTERNAL`, so no database text escapes.
5. Lines 60-62: write the outcome row. Line 63 returns the code.

The SQL function is `SECURITY DEFINER`: it runs with the rights of its owner
(`app_definer`), not the caller. That owner bypasses RLS, so the function checks for
itself:

```sql
UPDATE petitions p SET status = p_decision, advisor_id = aid,
       advisor_note = p_note, decided_at = now()
  FROM students s
 WHERE p.petition_id = p_petition AND p.status = 'open'
   AND s.student_id = p.student_id AND s.advisor_id = aid;
IF NOT FOUND THEN RETURN 'E_NOT_FOUND'; END IF;
```

It also returns `E_AUTH` with no advisor identity. "Not yours", "does not exist" and
"already decided" all give `E_NOT_FOUND`, so an advisor cannot probe which petition
numbers exist.

**Security notes**

- No agent tool and a separate role: a prompt injection cannot approve anything (T-01,
  T-04). `dispatch_rw` has no execute right on this function.
- RLS plus the `WHERE` in the function: two independent checks of "your advisee".
- POST only, with CSRF in the BFF: a link or image tag cannot approve (T-03).
- Audit before and after, with `approver`: the advisor cannot later deny the decision
  (repudiation, T-09).

**Weak points**

- The comparison is the student's **latest** syllabus, not one linked to this
  petition. Petitions have no syllabus column, so the figures may be about a different
  course than the one petitioned.
- The advisor sees no student transcript, name or hold here; only the ID, the
  justification and the comparison.
- If the second audit write fails after the commit, the API returns an error although
  the petition **was** decided (follows from the code order).
- An approved petition is never used up or expired. `app_register` just checks that
  one exists. For `closed_section` it also does `capacity = capacity + 1`
  (`002_rules.sql` line 83), and `app_drop` never lowers it, so the capacity stays
  raised.
- A `closed_section` petition names a course, not a section, so approval applies to
  every section of that course.
- The advisor's note is untrusted free text too. The student's agent receives it as
  `untrusted_text`, which taints the turn (`dispatch/service.py` lines 174-177). The
  module docstring mentions notes being returned here, but `queue` does not select
  `advisor_note`.
- No email is sent at decision time; `decide` never calls the mail server.
- Alerting ignores `phase="human"`.

**Check yourself**

1. *The queue SQL has no advisor filter. Why is it safe?* RLS adds the filter inside
   Postgres, using the identity set from the verified token.
2. *Why a SQL function instead of `GRANT UPDATE`?* The role can then only do this one
   checked change, even if the Python code has a bug.
3. *Why does the advisor see topic labels and not the syllabus?* To stop hostile text
   in a PDF from reaching the person who has approval power.
4. *Does approval enrol the student?* No. It only lets a later `app_register` skip
   one specific rule.

## Exam drill for this chapter

1. **Explain MCP in two sentences.** A standard JSON-RPC protocol through which a
   client discovers and calls tools offered by a server. Ours has one server with one
   tool, and the client is our own dispatch code, not the model.
2. **List the layers protecting an email.** Guard "earned" rule, dispatch reference
   check, internal network, mTLS, pinned tool definition, HMAC capability with expiry
   and single use, recipient from D4 under RLS, fixed templates, SMTP allow-list.
3. **mTLS versus HMAC?** mTLS authenticates the connecting program; the HMAC
   capability authorises one specific action for one student.
4. **What if the `MCP_HMAC_KEY` leaks?** An attacker could mint capabilities, but
   still needs a client certificate and access to `net_mcp`, can only send the four
   templates, and can only send each to the student's own address.
5. **What is the weakest point of C-15 today?** The approver sees only counts, not
   the content of the change.
