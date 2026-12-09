# Part 6: Mostafa

**Platform and DevSecOps.** You own Docker Compose and the images, audit, limits, the kill
switch, model locking, CI, the SBOM and the runbook. Report sections 4, 5 and 6.
Your threats: **T-05, T-08, T-12, T-14, T-18, T-19**.

Git history shows no commits under your name, and teammates committed much of this area. So
read this part carefully and run the commands yourself: you will be asked to explain it.

## Four ideas run through your whole area

1. **Segmentation.** Each part is in its own container; they talk only on shared networks.
2. **Least privilege.** Each container and database role gets only what it needs.
3. **Pinning.** Everything downloaded is named by an exact version and a hash.
4. **Gates.** CI runs checks on every push; a failed check is meant to stop the change.

## The running stack

```
 host 127.0.0.1:3000                                   host 127.0.0.1:8025
      |                                                        |
 [frontend] --net_edge-- [backend] --net_mcp-- [mail-mcp] -- [mailpit]
                          |      |                  |
                  net_app |      | net_data         |
              [qllm-worker]    [postgres] ----------+
```

`net_app`, `net_data` and `net_mcp` are **internal**: no route to the internet. The worker
is read-only, has no secrets, and has CPU and memory limits.

## Your files

| File | What it does |
| --- | --- |
| `docker-compose.yml`, `*/Dockerfile` | the stack and the images |
| `Makefile`, `.env.example`, `scripts/dev_certs.sh` | setup and commands |
| `backend/app/audit/` | write, verify and watch the audit log |
| `backend/app/limits/` | rate limit and spend ledger |
| `backend/app/dispatch/killswitch.py` | the off switch |
| `models/models.lock.yaml`, `scripts/model_lock.py` | pinned model files |
| `scripts/check_pins.py`, `check_licenses.py`, `aibom.py` | supply-chain gates |
| `.github/workflows/ci.yml` | the pipeline |
| `docs/runbook.md`, `docs/sbom/` | operations and component lists |

## Commands to know

```
make env        # create .env
make up         # build and start
make test       # unit tests
make db-test    # database rule tests
make verify     # attack tests (needs Docker)
make index      # rebuild the search index
```

`docker compose down -v` deletes the database so that schema changes apply.

## Pinning, and which gate catches what

| Thing | Pinned by |
| --- | --- |
| Python packages | version and hash (`--require-hashes`) |
| npm packages | exact version and lockfile |
| Container images | digest |
| CI actions | commit ID |
| Models | commit and SHA-256 per file |

| Attack | Gate |
| --- | --- |
| A tag such as `@v4` moved to bad code | commit pin + `check_pins.py` |
| A swapped package | lock hashes |
| A known vulnerability | pip-audit, npm audit, Trivy |
| A leaked key | gitleaks |
| A swapped model file | hash check, safetensors only |
| A forbidden licence | `check_licenses.py` |

An **SBOM** lists every component. An **AI-BOM** adds what scanners miss: models and data.
Trivy found 182 fixable high or critical issues in correctly pinned images, because a pin
freezes old vulnerabilities too. We now upgrade OS packages at build (DV-16): 182 to 0. The
price is that two builds of one commit can differ.

## The audit log (C-05)

Every action writes a **proposal** row and a **result** row. Each row's hash includes the
previous row's hash, computed by a database trigger so no writer can skip it (DV-04).

```sql
PERFORM pg_advisory_xact_lock(hashtext('app.audit_log'));
SELECT hash INTO prev FROM app.audit_log ORDER BY id DESC LIMIT 1;
NEW.prev_hash := coalesce(prev, repeat('0', 64));
NEW.hash := encode(digest(app.audit_payload(NEW.id, ...), 'sha256'), 'hex');
```

Update, delete and truncate raise an error. `python -m app.audit verify` or the admin page
checks the chain. Burst alerts warn about many refusals but never switch anything off by
themselves, because a noisy detector could take the service down.

## Limits and the kill switch

| Limit | Value |
| --- | --- |
| Chat requests | 15 a minute |
| Tool rounds per turn | 5 |
| Tokens | 1,024 per reply, 100,000 a session, 200,000 a day |
| Petitions | 3 open, 5 a day |
| Upload | 2 MB, 20 pages |
| Money | hard ceiling; then `E_BUDGET` and no calls |

The **kill switch** is a database flag checked before every write and mail call. If it
cannot be read, it counts as ON. It covers the agent's tools only, not uploads or the
advisor and admin pages.

## Your threats

**T-05 Malicious model file (Critical).** Old model formats run code when loaded. We load
safetensors only, check every file's hash and never trust remote code. VT-05 flips one bit
and the load is refused. A safely formatted model could still be backdoored.

**T-08 Budget exhaustion (Critical).** VT-08: five tool calls then `E_STEP_LIMIT`; at the
ceiling `E_BUDGET` with zero provider calls; 15 of 20 rapid requests allowed. Reaching the
ceiling stops the agent for everyone, by design.

**T-12 Slopsquatting (High).** An assistant invents a package name and an attacker
registers it. Defences: AI rules file, admission log, hash locks, review. VT-12 checks the
paperwork, not the installer.

**T-14 Unpinned action or image (High).** Rating raised in this milestone because the build
found digests and action IDs in our first inventory that did not exist. VT-14 plants four
unpinned items and the gate finds all four.

**T-18 Petition flood (High).** Caps inside the database function; VT-18 shows
`E_PETITION_CAP` and `E_PETITION_RATE`.

**T-19 Licence forbids production (High).** We switched to Qwen2.5-1.5B (Apache-2.0) and
added a licence gate. PyMuPDF is AGPL and recorded as an exception that **the team still
has to sign off**.

Also yours from the build: **T-23** (assistant writes a bad pin or sees a key), **T-24**
(pull-request code in CI: we use `pull_request` with read-only rights), **T-25** (frozen
vulnerable packages), **T-27** (in-memory stores block a second copy).

## CI

Jobs: unit, worker and mail tests; pin check; attack tests; image build with Trivy and
SBOM; AI-BOM and licence check; model scan; database smoke test; pip-audit and npm audit;
gitleaks secret scan.

## What to fix or admit

1. **`main` has no branch protection.** CI reports failures but blocks nothing. Turning it
   on takes minutes in GitHub settings and is the easiest win. Until then, never say
   "CI blocks merges".
2. **The audit chain breaks under simultaneous writes** (with Kareem). Reproduced: 13
   broken links in 1,600 inserts. An honest log then looks tampered with.
3. **The worker and mail containers can probably reach the passwordless dev login** (with
   Mikhael). Check `UNIGUIDE_ENV` and the compose networks.
4. **Burst alerts miss rejected tickets**, because they are logged as `E_TOKEN:<reason>`.
5. **Uploads are not rate limited**, and each costs about 70 seconds of CPU.
6. **`check_pins.py` misses lock lines without `==`.**
7. Postgres and Mailpit images are not scanned.
8. Your contribution row in the report is blank. Agree with the team what it says, and
   make it true.

## Questions you should expect

**Name the pins.** The five rows of the pinning table.

**A scanner passes. Are you safe?** No: it knows only published vulnerabilities, and not
our logic.

**How do you know the log was not edited?** Recompute the chain. A superuser who rewrites
every later hash would defeat it, so publish the head hash outside.

**What happens when the budget runs out?** The agent stops with a fixed message; nothing
else breaks.

**How do you stop the agent in an emergency?** An admin flips the kill switch; the runbook
gives the steps.
