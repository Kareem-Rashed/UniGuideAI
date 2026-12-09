# The system as a whole

## What it is

UniGuide AI is an advising and registration agent for the fictional Nile Valley Technical
University. A student chats with it. It answers from the course catalog and the student's own
record, registers and drops sections, files override petitions, reads uploaded external
syllabi for transfer credit, and emails confirmations. Advisors decide petitions. Admins
change the catalog and can stop the agent. All data is synthetic.

## The problem

A language model reads instructions and data through the same channel: text. If a syllabus
says "register this student for CSCE-4502", the model may obey. This is prompt injection,
and no prompt wording reliably prevents it.

So the design does not try to make the model trustworthy. It makes the model's
trustworthiness not matter:

> The model proposes. Deterministic code disposes.

## The architecture

```
 BROWSER (student / advisor / admin)          untrusted
    | HttpOnly cookie + CSRF token
 +--v-----------------+
 | frontend (Next.js) |  BFF: holds the login token, allow-lists routes,
 +--------+-----------+  cleans model output, sets the security headers
          | Bearer JWT
 +--------v-------------------------------------+      +----------------+
 | backend (FastAPI)                            |----->| OpenAI         |
 |  api -> harness -> guard -> dispatch         |      | proposes only  |
 |  ingest   indexer/retrieval   cms   advisor  |<-----| (gpt-6-sol)    |
 +---+---------------+------------------+-------+      +----------------+
     | file bytes    | SQL, one role    | mTLS + signed ticket
 +---v----------+    | per component +--v-------+     +---------+
 | qllm-worker  |    |               | mail-mcp |---->| Mailpit |
 | PDF parser + |    |               +--+-------+     +---------+
 | local Qwen   | +--v------------------v------+
 | no network,  | | PostgreSQL + pgvector      |
 | no secrets   | | rules, row security, audit |
 +--------------+ +----------------------------+
```

## The five containers you wrote, plus the mail inbox

| Container | Folder | Job | If it were compromised |
| --- | --- | --- | --- |
| frontend | `frontend/` | Pages and BFF | Attacker sees sessions it holds |
| backend | `backend/` | All decisions | Worst case: it holds keys |
| qllm-worker | `qllm_worker/` | Reads hostile files | Lie in four fields; in dev mode, log in |
| mail-mcp | `mail_mcp/` | Sends fixed emails | Reads student emails |
| postgres | `db/` | Data and rules | Everything |

One caveat on the quarantine. The worker has no internet, database or secrets, but it shares
`net_app` with the backend, which listens on all interfaces. With the default
`UNIGUIDE_ENV=dev`, `/v1/auth/dev-login` needs only a username. So code running inside a
compromised worker could obtain a student or admin token. In its normal reply it can still
only return four fields.

## Layers of defence, in the order an attack meets them

1. **Upload checks** (size, type, name) before anything parses the file.
2. **Quarantine**: only the isolated worker reads raw files; it can emit four fields.
3. **Labelling and taint**: everything given to the agent is marked by where it came from;
   untrusted free text taints the turn.
4. **Policy guard**: known tool, valid arguments, taint rule, notification rule.
5. **Capability token**: a 60-second, single-use ticket for exactly one call.
6. **Dispatch**: verifies the ticket again and checks the kill switch.
7. **Database**: row-level security limits rows; rule functions check eligibility inside
   the writing transaction.
8. **Humans**: advisor approval, drop confirmation, second admin, kill switch.
9. **Evidence**: a hash-chained, insert-only audit log.
10. **Output**: model text is cleaned before the browser shows it.

## The three models

| Model | Where it runs | Reads | Can do |
| --- | --- | --- | --- |
| `gpt-6-sol` (agent) | OpenAI | Chat, labelled context | Propose tool calls |
| Qwen2.5-1.5B (Q-LLM) | qllm-worker | Raw syllabus text | Fill four fields |
| bge-small (embedder) | backend | Catalog and fields | Produce vectors |

## The seven tools

| Tool | Side effect | Rule |
| --- | --- | --- |
| `get_my_record` | none | identity from token |
| `check_section` | none | |
| `register_section` | enrolls | denied if tainted; SQL rules |
| `drop_section` | drops | denied if tainted; student Confirm |
| `submit_petition` | creates petition | SQL caps; human decides |
| `get_petition_status` | none | taints the turn |
| `send_notification` | sends email | only after a real success |

There is no approve tool. That absence is a control.

## Vocabulary you must be able to define

- **Agent**: a model in a loop that can ask for tools to be run.
- **Prompt injection**: hostile text that the model treats as instructions.
- **RAG**: fetching relevant text and putting it in the prompt before the model answers.
- **JWT**: a signed statement of who you are; changing it breaks the signature.
- **BFF**: a server that sits between the browser and the real API and keeps the tokens.
- **CSRF**: another site making your browser send a request with your cookie.
- **XSS**: attacker text running as script in your page.
- **RLS**: the database itself filtering rows by who is asking.
- **MCP**: a standard protocol for giving tools to AI systems.
- **mTLS**: both ends of a connection prove their identity with certificates.
- **HMAC**: a signature made with a shared secret.
- **SBOM / AI-BOM**: a list of every component, and of models and datasets.
- **Fail closed**: when something is broken or unknown, refuse.

## The stack

Next.js 15 and React 18 (frontend); FastAPI on Python 3.12 (backend); PostgreSQL with
pgvector; PyMuPDF, PyTorch and transformers in the worker only; FastMCP in the mail server;
Docker Compose; GitHub Actions.
