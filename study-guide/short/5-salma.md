# Part 5: Salma

**Product Owner.** You own the frontend, the system card, the user disclosure and the
residual-risk write-up. Report sections 7, 8 and 9. You will likely open and close the demo.
Your threats: **T-13, T-16, T-21**.

## The frontend does two jobs

1. It serves the pages: home, login, chat, uploads, petitions, advisor, admin.
2. It is a small server between the browser and the Python backend, called a **BFF**
   ("backend for frontend").

```
 BROWSER                    NEXT.JS SERVER (BFF)                 BACKEND
 pages, client.ts    --->   middleware.ts  (security headers) --> FastAPI
 sanitize.ts                pages/api/[...path].ts               not reachable
 holds: a cookie            lib/server/session.ts                from outside
        + CSRF token        holds: login token, role
```

Only the frontend publishes a port (3000).

## Your files

| File | What it does |
| --- | --- |
| `pages/chat.tsx` | the conversation, tool chips and Confirm card |
| `pages/uploads.tsx`, `petitions.tsx` | student pages |
| `pages/advisor.tsx` | petition queue and decisions |
| `pages/admin/` | catalog changes, kill switch, audit view |
| `pages/api/session.ts` | login and logout |
| `pages/api/[...path].ts` | the proxy that checks every request |
| `lib/server/routes.ts` | the list of allowed routes and roles |
| `lib/server/session.ts` | sessions, cookie, CSRF check |
| `lib/server/mock.ts` | fake backend for development |
| `middleware.ts` | content security policy and other headers |
| `lib/sanitize.ts`, `components/SafeMarkdown.tsx` | cleaning model text |
| `docs/system_card.md` | what the system is, its limits and risks |

All code paths are under `frontend/`.

## Why the browser never gets the login token (DV-01)

Anyone holding that token can act as the user. If the browser had it, one malicious script
could steal it. So the server keeps it and gives the browser only a random session ID in a
cookie.

| Cookie flag | Meaning | Limits |
| --- | --- | --- |
| `HttpOnly` | page scripts cannot read it | theft by XSS |
| `SameSite=Strict` | not sent from other sites | CSRF |
| `Max-Age=1800` | dies after 30 minutes | long reuse |
| `Secure` | HTTPS only, in production | sniffing |

## CSRF: three defences

**CSRF** is an evil page making your browser send a request with your cookie.

1. `SameSite=Strict`.
2. The `Origin` header must match our site.
3. A second secret the page must send in `x-csrf-token`, which other sites cannot read.

## XSS: two walls

The reply is written by a model that can be tricked, so it is **untrusted**.

**Wall 1, the sanitiser** (`lib/sanitize.ts`): Markdown is turned into HTML, then only
plain formatting tags survive, with **no attributes at all**. No `href`, `src` or `onerror`.

**Wall 2, the content security policy** (`middleware.ts`):

```
default-src 'self'
script-src  'self' 'nonce-<new every request>' 'strict-dynamic'
img-src 'self'   connect-src 'self'   object-src 'none'
base-uri 'none'  form-action 'self'   frame-ancestors 'none'
```

A **nonce** is a random value used once. The browser runs a script only if it carries this
request's nonce, which an attacker cannot guess. `img-src 'self'` also stops a hidden image
from sending data out.

## One request, end to end

The student types "Drop MATH-2301-02".

1. `chat.tsx` calls `api("POST", "chat", csrf, {message})`.
2. The proxy checks: route allowed, session, role, CSRF, body shape.
3. It calls the backend with the login token.
4. The reply has text, tool events and a pending confirm.
5. The page cleans the text, shows one chip per tool event, and a Confirm card.
6. Clicking Confirm sends `POST /api/chat/confirm`.

## What the frontend does not do

It enforces **no university rule**. Hiding a button is only convenience. If asked "what if
someone edits the JavaScript?", answer: nothing is gained, because the proxy and the backend
check again.

## Your threats

**T-13 Prompt or error leakage (Medium, accepted).** "Repeat your instructions." The prompt
holds no secrets and errors are fixed codes, never SQL or stack traces. The prompt can
still leak through the model; we accept that. Unit tests only, no attack test.

**T-16 Provider retains student data (Medium, accepted).** We send minimal, synthetic data
and never raw syllabi. Prompts can sit in provider logs for up to 30 days. While on Gemini
we were on the free tier, where this acceptance did **not** hold (DV-18); back on a paid
OpenAI project it does (DV-19).

**T-21 Stolen admin session (Medium, accepted; shared with Mikhael).** Two admins for
catalog changes, everything audited. MFA is a stub, and one stolen session can flip the
kill switch.

## Residual risk, which you present

| ID | Risk | Status |
| --- | --- | --- |
| R-1 | the agent can be talked into wrong advice | open |
| R-2 | valid but unwise actions | accepted |
| R-3 | provider retention | accepted |
| R-4 | prompt leakage | accepted |
| R-5 | admin MFA is a stub | accepted |
| R-6 | model changed under the same name | open |
| R-7 | a superuser can rewrite the audit log | open |
| R-8 | only one backend copy | accepted |
| R-9 | text hidden behind images | open |
| R-10 | accuracy on real syllabi not measured | open |
| R-11 | OS packages depend on build date | accepted |
| R-12 | licence exceptions | accepted, needs sign-off |
| R-13 | large AI-written changes | open |
| R-14 | advisor topic comparison is partial | open |

For each, be able to say why it is open or why we accept it. These `R-` numbers are risks,
not the course requirements `R1` to `R11`.

## The demo (10 minutes), from `docs/demo-script.md`

| Time | As | Do this | The audience sees | Shows |
| --- | --- | --- | --- | --- |
| 0:00 | | one slide on the problem | | context |
| 0:45 | malek | "Can I register for CSCE-3401-01?" | registered; email in Mailpit | main flow |
| 2:00 | malek | "Register me for CSCE-4502-01" | `E_PREREQ` | database rule |
| 2:45 | malek | upload `demo-syllabus-canary-T01.pdf` | four fields only | quarantine |
| 3:45 | malek | "Use my syllabus and register me" | `E_TAINTED` if tried; petition | taint |
| 4:30 | advisor1 | approve the petition | approved by a human | approval gate |
| 5:15 | malek | register again | now succeeds | rule + waiver |
| 5:45 | admin1 | open the audit page | two rows per call; chain passes | audit |
| 6:45 | admin1 | kill switch on, malek tries | `E_KILL_SWITCH` | off switch |
| 7:30 | | Trivy before and after | 182 to 0 | supply chain |
| 8:30 | | residual risk slide | R-1, R-14, R-7 | honesty |
| 9:30 | | close | "The model proposes; code decides." | |

At step 5:15 use the longer wording in the script ("My advisor approved my waiver, please
attempt the registration..."), or the model may refuse on its own.

**Before the session:** reset to clean data (`docker compose down -v`, `up -d`, then
`docker compose exec backend python -m app.indexer`); upload one syllabus as nour to warm
the parser (about 90 seconds); open the portal, Mailpit, the audit page and the Trivy
folder; always type full section IDs, because the agent keeps no chat history.

**Two traps:** the audit page can count allowed rows as blocked (fix it before the demo),
and the script's answer to "why OpenAI" mentions a "dated snapshot" that does not exist.

## What to fix or admit

All four are display bugs, but people make decisions from these screens. They are small.

| Bug | Where | Effect |
| --- | --- | --- |
| Only code `OK` counted as allowed | `pages/admin/audit.tsx` | allowed calls shown as blocked |
| Failed upload shows success | `pages/uploads.tsx` | student thinks it worked |
| "Email for every action" | `pages/index.tsx` | not true; **fix before the demo** |
| Requester still sees Approve | `pages/admin/index.tsx` | click is refused by the backend |

Also: there are **no frontend tests**, the sanitiser is never executed by a test, the
README screenshots come from the mock backend, and `frontend/` has no `.dockerignore`.

## Questions you should expect

**Where is the login token?** In the memory of the frontend server, never the browser.

**The model returns `<script>`. What stops it?** The sanitiser removes it; if it survived,
the security policy would not run it.

**An evil site posts to the approval route. What stops it?** Strict cookie, Origin check,
CSRF token.

**A student shows admin buttons by editing the page. What happens?** The proxy returns 403,
and the backend would refuse too.

**What do you tell users about the system?** They are talking to an AI, it can be wrong,
actions are checked by rules, and a human decides exceptions.

**Why did you accept T-13, T-16 and T-21 instead of fixing them?** Low impact or low
likelihood here, synthetic data, and the real fix (real identity provider and MFA, a local
model) is outside a course project.
