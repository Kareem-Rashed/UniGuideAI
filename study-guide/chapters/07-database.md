# The database

## How this part works

UniGuide AI keeps all of its lasting data in one PostgreSQL 16 database with the
`pgvector` extension (an add-on that stores and compares embedding vectors). Everything
under `db/` does one of three things:

1. **Builds the database** (`db/migrations/`): tables, rules, roles, permissions.
2. **Fills it with invented data** (`db/seed/`): a made-up university called NVTU.
3. **Proves the protections work** (`db/tests/`): SQL tests in a throwaway container.

The main idea to defend in the exam is this: **the database does not trust the
application**. The Python backend is checked a second time by Postgres itself, through
grants, constraints, triggers, row-level security and a few controlled functions. If a
Python bug asks for another student's transcript, Postgres returns nothing.

There is also a limit to that idea, and you must be able to say it. The database trusts
whoever holds a role's password to tell it which student is calling. The protection is
strong against bugs and against a model that proposes bad actions. It is weak against an
attacker who fully controls the backend process.

### Start-up order

The official Postgres container image runs every file in
`/docker-entrypoint-initdb.d/` in name order, **only when the data volume is empty**.
`docker-compose.yml` mounts `db/migrations` there and `db/seed/out` at `/seed`.

```text
 first start on an empty volume (runs as the superuser "postgres")

 001_schema.sql     tables, constraints, audit triggers
        |
 002_rules.sql      app_definer role, rule functions
        |
 003_roles_rls.sql  component roles, grants, row-level security
        |
 004_login.sh       LOGIN + password for the 8 roles, from env vars
        |
 005_seed.sh <----- /seed/SHA256SUMS check ---- db/seed/out/seed.sql
        |                                              ^
 006_ops.sql        3 more roles, llm_usage            |
        |                                       db/seed/generate.py
 007_login_ops.sh   LOGIN for those 3 roles
```

These are not "migrations" in the usual sense. There is no version table and nothing
upgrades an existing database. To apply a schema change you must delete the volume
(`docker compose down -v`) and start again.

### Who talks to the database at run time

```text
 backend process (backend/app/db.py: one role per component)
   ingest/    -> ingest_writer   -> uploads, syllabi            (D1)
   cms/       -> catalog_admin   -> courses, sections, ...      (D2)
   indexer/   -> indexer         -> reads D1+D2, writes chunks  (D3)
   retrieval/ -> retriever       -> chunks, memory              (D3, D7)
   dispatch/  -> dispatch_rw     -> reads D4/D6, calls app_*()  (D4, D6)
   advisor/   -> advisor_rw      -> petitions, app_decide_...   (D6)
   audit/     -> audit_append    -> INSERT audit_log            (D5)
              -> audit_reader    -> SELECT audit_log
   limits/    -> spend_ledger    -> llm_usage
   killswitch -> flag_admin      -> system_flags

 mail-mcp container (mail_mcp/server.py)
              -> mail_reader     -> students.email of one student
```

`D1` to `D7` are the data stores from the Milestone 1 design: D1 syllabi, D2 catalog,
D3 vector index, D4 student records, D5 audit log, D6 petitions, D7 memory. D8 is the
model context, which lives only in memory and has no table.

### Entity relationship overview

An arrow `A --> B` means "A has a foreign key to B". A **foreign key** is a column that
must match an existing row in another table.

```text
  CATALOG (D2)                       STUDENT RECORDS (D4)

  courses <---- prerequisites        advisors <---- students
   ^  ^  ^      (2 FKs: course,                     ^ ^ ^ ^
   |  |  |       prereq)                            | | | |
   |  |  +------ sections <------ enrollments ------+ | | |
   |  |                                               | | |
   |  +--------- transcript --------------------------+ | |
   |                                                    | |
   |                                  holds ------------+ |
   |                                                      |
   +------------ petitions (D6) --> students, advisors    |
                                                          |
  SYLLABI (D1)                                            |
   uploads ------------------------------> students ------+
      ^                                       ^
      |  (1 to at most 1)                     |
   syllabi ---------------------------------->+
      .  topics_covered[] checked against topics by a trigger
      .
  INDEX (D3)                 MEMORY (D7)
   chunks --> students        memory --> students
   (ref_id is plain text, not a foreign key)

  NO foreign keys at all:
   topics, catalog_change_requests, system_flags,
   audit_log (D5), llm_usage
```

`audit_log` has no foreign keys on purpose (inferred): its `user_id` can be a student,
an advisor, an admin or the string `unknown`, and a log row must never be refused because
something it mentions does not exist.

### Row-level security, from scratch

**Grants** answer the question "may this role read this table?". They cannot answer "which
rows?". If `dispatch_rw` may `SELECT` from `transcript`, a grant alone lets it read all
10,793 rows, for all 500 students.

**Row-level security (RLS)** answers the second question. You do two things:

```sql
ALTER TABLE transcript ENABLE ROW LEVEL SECURITY;

CREATE POLICY own_transcript ON transcript FOR SELECT TO dispatch_rw
    USING (student_id = app.current_student());
```

After this, Postgres adds the `USING` condition to every query that `dispatch_rw` runs on
`transcript`. `SELECT * FROM transcript` with no `WHERE` returns only the caller's rows.
The application cannot forget the filter, because the application does not write it.

The rules to remember:

- **Default deny.** If RLS is on and no policy matches your role, you see zero rows.
- `USING (...)` filters rows that already exist (read, update, delete).
- `WITH CHECK (...)` tests rows being written (insert, or the new version on update).
- A read that is filtered out is silent: 0 rows, no error. A write that fails
  `WITH CHECK` raises the error `insufficient_privilege`.
- A superuser, a table owner, and any role with `BYPASSRLS` skip RLS.

**Where does "the caller" come from?** Postgres lets a session store its own named
settings. The backend runs this at the start of each transaction
(`backend/app/db.py`, lines 45-49):

```python
with conn.transaction():
    if student_id is not None:
        conn.execute("SELECT set_config('app.current_student_id', %s, true)",
                     (student_id,))
```

The third argument `true` means "local": the setting is erased when the transaction ends,
so it cannot leak into the next request. The value must come from a verified **JWT** (a
signed token that says who you are), never from a request body or from model output.

If nothing is set, `app.current_student()` returns `NULL`. In SQL, `student_id = NULL` is
never true, so the caller sees nothing. This is **failing closed**: a mistake removes
access instead of granting it.

### SECURITY DEFINER, from scratch

Normally a SQL function runs with the permissions of whoever calls it (**SECURITY
INVOKER**). A **SECURITY DEFINER** function runs with the permissions of its **owner**.

That lets you say: "`dispatch_rw` may not insert into `enrollments`, but it may call
`app_register`, which inserts only after checking every rule." The function is the only
door, and the rules are inside the door.

```text
  dispatch_rw --INSERT INTO enrollments--> refused (no grant)

  dispatch_rw --SELECT app_register('CSCE-3104-01')--+
                                                     | now runs as app_definer
                              check identity, hold,  |
                              prerequisites, credits,|
                              seats, then INSERT <---+
```

A definer function is powerful, so it needs four precautions, all present here:

1. **A weak owner.** The owner is `app_definer`, not the superuser. It cannot log in and
   holds only the grants the functions need.
2. **A fixed `search_path`.** The `search_path` is the list of schemas Postgres searches
   when you write a table name without a schema. Without `SET search_path` a caller could
   create a fake `students` table in their temporary schema and the function would read
   it.
   `app, pg_temp` puts the temporary schema last.
3. **No public execute.** Postgres lets everyone execute new functions by default.
   `003` revokes that.
4. **Identity not taken from arguments.** No function has a `student_id` parameter. Each
   reads the session setting.

`app_definer` also has `BYPASSRLS`. So **inside these functions RLS does not protect
anything**. Each function must filter by `sid` or `aid` itself. Read them with that in
mind.

### The roles at a glance

| Role | Reads | Writes | Row filter |
|---|---|---|---|
| `ingest_writer` | uploads, syllabi, topics | uploads, syllabi | own rows |
| `catalog_admin` | catalog, change requests | same | none needed |
| `indexer` | courses, prereqs, syllabi, topics | chunks | all rows |
| `retriever` | chunks, memory | memory | catalog or own |
| `dispatch_rw` | D4, D6, catalog, flags | only via `app_*` | own rows |
| `advisor_rw` | advisees, topics, advisors | via 1 function | own advisees |
| `audit_append` | nothing | insert audit_log | n/a |
| `flag_admin` | system_flags | update flags | n/a |
| `audit_reader` | audit_log | nothing | n/a |
| `spend_ledger` | llm_usage | insert llm_usage | n/a |
| `mail_reader` | students (2 columns) | nothing | one student |
| `app_definer` | what functions need | what functions need | bypasses RLS |

## Migrations: schema

### `db/migrations/001_schema.sql`

**Owner:** Kareem Rashed · **Controls/threats:** C-02, C-05, C-08, C-12, C-15, C-16;
T-07, T-09, T-18, T-21 · **Size:** 227 lines

**What it is for** - It creates the extensions, the `app` schema, every table except
`llm_usage`, and the triggers for topics and the audit chain. The `CHECK` constraints in
this file are the last line of defence for data that arrives from untrusted places.
Without this file nothing else can run.

**Connections** -
- Called by: the Postgres image on first start; `db/tests/run_smoke.sh`.
- Calls: extensions `vector` and `pgcrypto`.
- Reads/writes: creates all D1-D7 tables; inserts the one `system_flags` row.

**Walkthrough**

#### Setup (lines 6-12)

```sql
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE SCHEMA IF NOT EXISTS app;
SET search_path = app, public;
```

`BEGIN` ... `COMMIT` (line 227) makes the file all-or-nothing. `vector` adds the vector
column type and similarity operators. `pgcrypto` adds `digest()` for SHA-256. Both are
installed before line 12, so they live in the `public` schema, and our tables live in
`app`.

#### `courses` (lines 15-21)

| Column | Type and rule | Meaning |
|---|---|---|
| `course_code` | primary key, `^[A-Z]{4}-[0-9]{4}$` | e.g. `CSCE-4502` |
| `title` | not null, at most 200 chars | display name |
| `credits` | 0 to 6 | counts toward the 18 cap |
| `description` | at most 4000 chars | text that gets embedded |
| `restricted` | boolean, default false | final-year only (see weak points) |

A **primary key** is the column that identifies a row uniquely. A **CHECK** is a
condition every row must satisfy, or the write fails.

#### `prerequisites` (lines 23-29)

One row means "to take `course_code` you must have passed `prereq_code`". Both columns
are foreign keys to `courses`. `min_grade_points` is `numeric(3,2)` with default `2.00`,
which is a C. The primary key is the pair, so a requirement cannot be listed twice.
`CHECK (course_code <> prereq_code)` stops a course requiring itself. It does **not**
stop longer loops (A needs B, B needs A).

#### `sections` (lines 31-39)

A section is one timetabled class of a course.

```sql
section_id   text PRIMARY KEY CHECK (section_id ~ '^[A-Z]{4}-[0-9]{4}-[0-9]{2}$'),
...
capacity     smallint NOT NULL CHECK (capacity > 0),
seats_taken  smallint NOT NULL DEFAULT 0,
CHECK (seats_taken BETWEEN 0 AND capacity),
CHECK (left(section_id, 9) = course_code)
```

`~` means "matches this regular expression". The same pattern is used by the tool
contract, so a section ID with SQL punctuation in it fails twice. `seats_taken` is a
stored counter. The seat rule is a table constraint, so even a buggy function cannot
oversell: the write fails. The last check ties the ID to its course, so `CSCE-4502-01`
cannot belong to `MATH-1001`.

#### `topics` (lines 42-45)

The fixed list of 40 topics, IDs `T001` to `T040`. This is part of **contract 5**: the
**Q-LLM** (the quarantined model that reads untrusted syllabus text) may only output IDs
from this list. It cannot send a sentence of its own back to the system.

#### `catalog_change_requests` (lines 48-57)

The queue for **C-15**, the two-admin rule for catalog edits.

- `id` is `bigserial`, an auto-incrementing number.
- `proposed_by`, `approved_by`: admin identifiers as plain text.
- `diff`: `jsonb` (parsed JSON), the proposed courses and sections.
- `status`: `pending`, `approved`, `rejected` or `applied`.
- `created_at`, `decided_at`: timestamps.

```sql
CHECK (approved_by IS NULL OR approved_by <> proposed_by)
```

If an approver is recorded, they cannot be the proposer. The CMS writes the approver and
the new status together (`backend/app/cms/service.py`, `decide`).

#### `advisors` and `students` (lines 60-72)

`advisors` is ID, name, email. `students` has a 7-digit `student_id`, `name`, `email`,
`program`, and `advisor_id` (may be null). The comment on `email` matters: when the
agent sends a notification, the recipient is read from this column only. The model can
never supply an address (invariant 8, T-10).

#### `transcript` (lines 74-81)

One row per course attempt. The primary key is (`student_id`, `course_code`, `term`), so
a course can be repeated in another term but not twice in one term. `grade` must be one
of 12 letters, including `W` (withdrawn). `grade_points` is 0 to 4 and is what the
prerequisite rule compares. Nothing in the database forces the points to match the
letter.

#### `holds` (lines 83-88)

A hold blocks registration. `kind` is `financial`, `registrar` or `advising`. `active`
lets a hold be lifted without deleting its history.

#### `enrollments` (lines 90-95)

Current registrations: (`student_id`, `section_id`, `created_at`). The primary key stops
the same student being in a section twice. There is no term column, so the model assumes
one registration term at a time.

#### `petitions` (lines 98-110)

A request from a student to an advisor to waive a rule.

- `kind`: `prereq_waiver`, `overload` or `closed_section`. The kind decides which one
  rule an approval waives (DV-05).
- `justification` and `advisor_note`: at most 1000 chars, marked **untrusted free
  text**. They can contain attack text, so the UI must escape them (T-03) and the agent
  treats the note as tainted data.
- `status`: `open`, `approved` or `rejected`.

```sql
CHECK ((status = 'open') = (advisor_id IS NULL AND decided_at IS NULL))
```

Read this as two true/false values that must be equal. An open petition must have no
advisor and no decision time. A decided petition must have at least one of them. It does
not require both (see weak points).

#### `uploads` (lines 113-120)

One row per file a student uploads. The file bytes are **never stored**.

- `upload_id`: a random **UUID** (a 128-bit identifier that cannot be guessed).
- `owner_student_id`: who uploaded it.
- `filename`: display only (DV-08).
- `status`: `pending`, `parsed`, `failed`.

```sql
filename text NOT NULL CHECK (filename ~ '^[A-Za-z0-9][A-Za-z0-9 ._()-]{0,119}$'),
```

The first character must be a letter or digit; the whole name is at most 120 chars from a
safe set. No slashes (path tricks) and no angle brackets (HTML).

#### `syllabi` (lines 122-132)

What the quarantined model extracted. `upload_id` is `UNIQUE`, so one upload produces at
most one syllabus. Only four content fields exist: `course_code` (an external code such
as `SEC 201`), `credit_hours` (0 to 6), `topics_covered` (a text array of at most 50
items) and `match_confidence` (0 to 1).

This is the strongest anti-injection fact in the schema. There is **no column where
prose from a hostile PDF could be stored** (C-08, invariant 4). A "ignore your
instructions" sentence has nowhere to go.

#### `check_topics()` and trigger `syllabi_topics` (lines 134-144)

A **trigger** is a function that Postgres runs automatically when a table changes.

```sql
IF EXISTS (SELECT 1 FROM unnest(NEW.topics_covered) t
           WHERE t NOT IN (SELECT topic_id FROM app.topics)) THEN
    RAISE EXCEPTION 'E_SCHEMA' USING ERRCODE = 'check_violation';
END IF;
RETURN NEW;
```

Line by line: `NEW` is the row about to be written. `unnest` turns the array into rows.
If any element is not a known topic ID, the write is aborted with the fixed code
`E_SCHEMA`. Otherwise the row passes through. It fires `BEFORE INSERT OR UPDATE`, once
per row. A trigger is needed because a foreign key cannot apply to the elements of an
array.

#### `chunks` and its indexes (lines 148-158)

The vector index, D3. An **embedding** is a list of numbers that represents the meaning
of a text; similar texts have nearby numbers.

- `source`: `catalog` or `syllabus`.
- `owner_student_id`: null for catalog, the uploader for a syllabus.
- `ref_id`: course code or syllabus ID, as plain text.
- `content`: at most 2000 chars.
- `embedding`: `vector(384)`, the output size of the `bge-small` model.

```sql
CHECK ((source = 'catalog') = (owner_student_id IS NULL))
```

A catalog chunk can have no owner, and a syllabus chunk must have one. So a bug cannot
create a "private" row that everyone sees, or an ownerless syllabus (T-06, T-07).

Line 157 builds an **HNSW** index (a graph structure for fast approximate "nearest
vector" search) using cosine distance. Line 158 is an ordinary index on the owner.

#### `memory` (lines 161-167)

Short summaries of earlier turns. Key: (`student_id`, `session_id`). `summary` is at
most 2000 chars. `backend/app/harness/memory.py` deletes a student's other sessions when
it loads a new one.

#### `system_flags` (lines 171-177)

Key/value switches with `changed_by` and `changed_at`. Line 177 inserts
`agent_kill_switch = false`. The **kill switch** stops all agent side effects. The code
treats a missing or unreadable row as ON (`backend/app/dispatch/killswitch.py`).

#### `audit_log` (lines 180-193)

The tamper-evident record, D5.

- `id`, `ts`: order and time.
- `phase`: `proposal`, `result`, `human` or `admin`.
- `user_id`, `agent_session`, `capability_id`: who, in which chat, with which token.
- `tool`, `arguments`, `verdict`, `approver`: what was asked and what happened.
- `prev_hash`, `hash`: the chain. `hash` is `UNIQUE`.

A **hash** (SHA-256) is a fingerprint of some text: change one character and it changes
completely. In a **hash chain** each row's fingerprint includes the previous row's
fingerprint, so editing an old row breaks every link after it.

#### `audit_chain()` (lines 196-206)

```sql
PERFORM pg_advisory_xact_lock(hashtext('app.audit_log'));
SELECT hash INTO prev FROM app.audit_log ORDER BY id DESC LIMIT 1;
NEW.prev_hash := coalesce(prev, repeat('0', 64));
NEW.ts := clock_timestamp();
NEW.hash := encode(public.digest(app.audit_payload(NEW.id, NEW.ts, ...,
                NEW.prev_hash), 'sha256'), 'hex');
RETURN NEW;
```

Step by step:

1. Take an **advisory lock** (a lock on a number we choose, not on a row), held until
   the transaction ends. Only one writer computes a link at a time.
2. Read the hash of the row with the highest `id`.
3. If the table is empty, use 64 zeros (the "genesis" value).
4. Overwrite `ts` with the database clock. The writer's time is ignored.
5. Build the canonical string, hash it, store it as hex.
6. Return the modified row.

Whatever the writer sent for `ts`, `prev_hash` and `hash` is replaced. The application
sends empty strings (`backend/app/audit/writer.py`). This is DV-04.

#### `audit_payload()` (lines 209-216)

```sql
SELECT concat_ws('|', id::text,
    to_char(ts AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
    phase, user_id, coalesce(agent_session::text, ''),
    coalesce(capability_id, ''), tool, arguments::text,
    verdict, coalesce(approver, ''), prev_hash)
```

It joins the fields with `|` in a fixed order, with time in UTC to the microsecond and
empty strings for nulls. `canonical_payload` in `backend/app/contracts/audit.py` builds
the same string in Python, so the verifier can recompute each hash independently.
`IMMUTABLE` tells Postgres the output depends only on the inputs.

Note that `audit_chain` is defined above `audit_payload`. That works because a
`plpgsql` function body is only looked up when it runs.

#### Trigger `audit_chain` and `audit_immutable()` (lines 218-225)

Line 218 runs `audit_chain` before every insert. `audit_immutable()` does one thing:
raise `E_AUDIT_IMMUTABLE`. It is attached to `UPDATE OR DELETE` (per row) and to
`TRUNCATE` (per statement, because truncate does not visit rows). So even a role that
had the grant, including the superuser in normal use, cannot change history without
first disabling the trigger.

**Security notes**

- Remove the `chunks` check and an indexer bug could publish one student's syllabus to
  everyone.
- Remove the `seats_taken` check and a race or bug could oversell a class.
- Remove `check_topics` and arbitrary strings could enter `syllabi.topics_covered`.
- Remove `audit_immutable` and the only thing stopping edits is the grants.
- Length limits cap how much hostile text can be stored (C-02, T-18).

**Weak points** (all reproduced on a throwaway database unless marked)

- **The audit chain breaks under concurrent writes.** `id` gets its value from the
  sequence *before* the trigger takes the lock. Writer A can take id 5, writer B id 6,
  and B can lock first. Then row 5 links to row 6, while the verifier walks in id order.
  A test with 8 parallel writers and 1600 inserts left **13 broken links**. The verifier
  (`backend/app/audit/verify.py`) would report tampering that never happened. A fix is to
  assign `NEW.id := nextval(...)` inside the trigger after the lock.
- **A writer may choose its own `id`.** `audit_append` may insert `id = 1000000`. That
  would make every later row link to it and break verification. It is detectable, not
  hidden.
- **No outside anchor** (inferred). A superuser could disable the trigger, rewrite rows
  and recompute every hash, or delete the newest rows. The chain alone cannot show
  either.
- **`check_topics` lets a NULL element through.** `ARRAY[NULL]` was accepted, because
  `NULL NOT IN (...)` is not true.
- **C-15 is only partly in SQL.** A row with `status = 'applied'` and no `approved_by`
  is accepted.
- A petition can be `approved` with no `advisor_id` if `decided_at` is set.
- Prerequisite loops are accepted by the database.
- `courses.restricted` is stored but no rule or application code reads it.
- Nothing forces `syllabi.owner_student_id` to equal the owner of its upload.
- A name such as `(draft).pdf` passes the Python cleaner
  (`backend/app/ingest/checks.py`, `safe_filename`) but fails the `uploads` CHECK,
  because it starts with `(`.
- `|` is not escaped in `audit_payload`, so two different field splits could in theory
  give the same string (inferred, hard to exploit).

**Check yourself**

1. *Why is a topic check done by a trigger and not a foreign key?* The topics are
   elements of an array, and foreign keys cannot apply to array elements.
2. *Who computes the audit hash, and why does that matter?* A database trigger. Any
   writer gets the same chain and cannot supply its own hash or timestamp.
3. *Can a hostile syllabus store a sentence in the database?* No. `syllabi` has only a
   regex-bound code, two bounded numbers and a list of known topic IDs. The filename is
   stored, with a restricted character set.

## Migrations: rules, roles and row-level security

### `db/migrations/002_rules.sql`

**Owner:** Kareem Rashed · **Controls/threats:** C-02, C-06, C-07, C-11; T-01, T-04,
T-11, T-17, T-18 · **Size:** 148 lines

**What it is for** - It holds the only code paths that can enrol a student, drop a
section, create a petition or decide one (DV-03). The eligibility rules run in the same
transaction as the write (invariant 6). Without this file the model's proposals would be
limited only by Python checks.

**Connections** -
- Called by: `backend/app/dispatch/service.py` (`SELECT app_register(%s)`,
  `app_drop`, `app_submit_petition`); `backend/app/advisor/service.py`
  (`app_decide_petition`).
- Calls: `pg_advisory_xact_lock`, `current_setting`.
- Reads/writes: `students`, `sections`, `courses`, `prerequisites`, `transcript`,
  `holds`, `enrollments`, `petitions`.

**Walkthrough**

#### Role `app_definer` (lines 13-17)

```sql
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_definer') THEN
        CREATE ROLE app_definer NOLOGIN NOINHERIT BYPASSRLS;
    END IF;
END $$;
```

A `DO` block is a one-off anonymous program. Roles belong to the whole database server,
so it checks first. `NOLOGIN`: nobody can connect as it. `NOINHERIT`: it would not
automatically gain the rights of roles it joined. `BYPASSRLS`: the functions it owns see
all rows and filter by themselves.

#### `current_student()` (lines 19-21)

```sql
SELECT nullif(current_setting('app.current_student_id', true), '')
```

`current_setting(name, true)` returns the setting, or null if it was never set (the
`true` means "do not raise an error"). `nullif(x, '')` turns an empty string into null.
Both "never set" and "set to empty" therefore become null, which matches no row.
`STABLE` means it gives the same answer throughout one statement.

#### `has_approved_petition(p_student, p_course, p_kind)` (lines 24-29)

Returns true if an `approved` petition exists for exactly that student, course and kind.
Because all three must match, a waiver for one course waives nothing else, and an
`overload` approval never waives a prerequisite. It is not itself a definer function; it
is only called from inside `app_register`, so it runs as `app_definer`.

#### `app_register(p_section)` (lines 33-89)

```sql
CREATE FUNCTION app_register(p_section text) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
```

It returns a short code and never a Postgres error message in normal use (C-11).
Declared variables: `sid` (the caller), `sec` (the section row), `cur` (current credits).

**Step 1, identity (line 40).** No identity, or an identity that is not a student:
`E_AUTH`.

**Step 2, input shape (line 41).** Null or not matching the section pattern:
`E_INVALID`. A value like `CSCE-4502-01'; DROP TABLE ...` stops here. It could not have
executed anyway, because the application passes it as a **bound parameter** (sent
separately from the SQL text).

**Step 3, lock the section (lines 44-49).**

```sql
SELECT s.section_id, s.course_code, s.capacity, s.seats_taken, c.credits
  INTO sec
  FROM sections s JOIN courses c USING (course_code)
 WHERE s.section_id = p_section
   FOR UPDATE OF s;
IF NOT FOUND THEN RETURN 'E_NOT_FOUND'; END IF;
```

`FOR UPDATE OF s` locks that section row until the transaction ends. A second student
registering for the same section waits, then reads the updated seat count. This is how
two people cannot both take the last seat.

**Step 4, lock the student (line 52).** An advisory lock keyed on the student ID. Without
it, the same student could register for two different sections at once; each call would
see 15 credits and both would pass the cap. A **race condition** is exactly this: two
actions check before either one writes.

**Step 5, already enrolled (lines 54-57).** Joins `enrollments` to `sections` and looks
for the same **course**, not the same section. Result: `E_ALREADY_ENROLLED`.

**Step 6, holds (lines 59-61).** Any active hold gives `E_HOLD`. There is no petition
check here, so a hold can never be waived.

**Step 7, prerequisites (lines 63-70).**

```sql
IF NOT app.has_approved_petition(sid, sec.course_code, 'prereq_waiver')
   AND EXISTS (
    SELECT 1 FROM prerequisites p
     WHERE p.course_code = sec.course_code
       AND NOT EXISTS (SELECT 1 FROM transcript t
                        WHERE t.student_id = sid AND t.course_code = p.prereq_code
                          AND t.grade_points >= p.min_grade_points)) THEN
    RETURN 'E_PREREQ';
END IF;
```

Read the double negative slowly: "there exists a prerequisite for which there is no
passing transcript row". A `D` (1.0) or a `W` (0.0) is below 2.00, so it does not count.
Only the NVTU transcript counts. An uploaded external syllabus never satisfies a
prerequisite by itself; an advisor must approve a waiver.

**Step 8, credit cap (lines 72-77).** Sum the credits of everything the student is
enrolled in. If adding this course passes 18 and there is no approved `overload`
petition for this course: `E_CREDITS`. Exactly 18 is allowed.

**Step 9, seats (lines 79-84).**

```sql
IF sec.seats_taken >= sec.capacity THEN
    IF NOT app.has_approved_petition(sid, sec.course_code, 'closed_section') THEN
        RETURN 'E_SEATS';
    END IF;
    UPDATE sections SET capacity = capacity + 1 WHERE section_id = p_section;
END IF;
```

With an approved `closed_section` petition the function raises the capacity by one. It
must, because the table check `seats_taken <= capacity` would otherwise reject the
update.

**Step 10, write (lines 86-88).** Insert the enrollment, increase `seats_taken`, return
`OK`. All of this is one transaction: any error undoes everything.

#### `app_drop(p_section)` (lines 91-102)

1. No identity: `E_AUTH`.
2. Bad shape: `E_INVALID`.
3. `PERFORM 1 ... FOR UPDATE` locks the section (`PERFORM` runs a query and discards the
   result).
4. Delete the row for **`sid`** and that section. Because the filter includes `sid`, a
   student cannot drop a classmate.
5. Nothing deleted: `E_NOT_ENROLLED`. This is checked before touching the counter, so
   repeated drops cannot push `seats_taken` down.
6. Decrease the counter, return `OK`.

The student's explicit Confirm for a drop (C-07) is checked in Python
(`backend/app/dispatch/confirm.py`), not here.

#### `app_submit_petition(p_course, p_kind, p_justification)` (lines 105-129)

- Lines 111-115 check identity, the course code pattern, the kind, the justification
  length (null or over 1000 is refused) and that the course exists.
- Line 117 takes a per-student advisory lock, so parallel calls cannot all count "2" and
  all insert.
- Lines 118-120: 3 or more open petitions gives `E_PETITION_CAP`.
- Lines 121-124: 5 or more created in the last 24 hours (open or not) gives
  `E_PETITION_RATE`.
- Lines 126-128: insert and return `OK:<id>`. Dispatch splits that string.

These caps stop an agent, or a student using it, from flooding an advisor's queue (T-18,
C-02). The student cannot pass a status, advisor or note, so they cannot create a
pre-approved petition.

#### `app_decide_petition(p_petition, p_decision, p_note)` (lines 132-146)

The only approval path (R10). The agent has no tool for it, and `dispatch_rw` has no
execute right on it.

```sql
UPDATE petitions p SET status = p_decision, advisor_id = aid,
       advisor_note = p_note, decided_at = now()
  FROM students s
 WHERE p.petition_id = p_petition AND p.status = 'open'
   AND s.student_id = p.student_id AND s.advisor_id = aid;
IF NOT FOUND THEN RETURN 'E_NOT_FOUND'; END IF;
```

`aid` comes from the setting `app.current_advisor_id`. The `WHERE` enforces two rules at
once: only an `open` petition can be decided (no re-deciding), and only by the student's
own advisor. Both failures return the same `E_NOT_FOUND`, so an advisor cannot probe
which petition numbers exist. This line matters a lot because the function bypasses RLS:
`s.advisor_id = aid` is the **only** database check of advisor ownership on this write.

**Security notes**

- Remove `SECURITY DEFINER` and you would have to grant direct writes to `dispatch_rw`,
  so a bug could enrol anyone without checks.
- Remove `SET search_path` and a caller could shadow a table with a temporary one.
- Remove either lock and concurrent calls can break the seat or credit rule.
- Remove the `sid` filter in `app_drop` and any student could drop any other.

**Weak points**

- **A `closed_section` approval raises capacity permanently.** Reproduced: 20/20 became
  21/21 after register, then 21/20 after drop. The extra seat is then open to anyone.
- **Approvals never expire and are never used up.** `has_approved_petition` only looks
  for a matching approved row, so the same waiver works again after a drop.
- An `overload` approval removes the cap for that course with no upper limit.
- **A passed course can be registered again.** Nothing checks the transcript for the
  course itself (reproduced for CSCE-2301).
- No timetable clash check, and `restricted` is not enforced.
- **A null `p_kind` raises a raw SQL error** instead of `E_INVALID`, because
  `NULL NOT IN (...)` is not true (reproduced). `p_decision` null has the same pattern
  (inferred). The Python schemas block both before they reach SQL.
- The kill switch is not checked in SQL; only the Python dispatcher checks it.

**Check yourself**

1. *Two students request the last seat at the same moment. What happens?* The first locks
   the section row. The second waits, reads the new count and gets `E_SEATS`.
2. *Which rule can no petition waive?* An active hold.
3. *Why does `app_register` have no `student_id` parameter?* So no caller, and no model
   output, can choose whose record changes. Identity comes from the session setting.
4. *Why must the function filter rows itself?* Its owner has `BYPASSRLS`.

### `db/migrations/003_roles_rls.sql`

**Owner:** Kareem Rashed · **Controls/threats:** C-04, C-05, C-06, C-15; T-02, T-06,
T-09 · **Size:** 133 lines

**What it is for** - It creates one database role per backend component, gives each the
smallest set of permissions (**least privilege**), moves the definer functions to
`app_definer`, and turns on row-level security. This is the file behind "a bug in one
component cannot reach another component's data".

**Connections** -
- Called by: the Postgres image; both test scripts.
- Used by: `backend/app/db.py` (`connect(role, ...)`) and `mail_mcp/server.py`.

**Walkthrough**

#### Creating the roles (lines 7-16)

A loop over eight names creates each role if missing with `NOLOGIN NOINHERIT`.
`format('... %I ...', r)` quotes the name safely as an identifier. They get passwords
later, so no password ever appears in the repository.

#### Closing the doors first (lines 18-24)

```sql
REVOKE ALL ON SCHEMA app FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA app FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA app FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA app FROM PUBLIC;
```

`PUBLIC` means "every role". The important line is the functions one, because Postgres
grants function execution to everyone by default. Then each role gets `USAGE` on the
schema (without it a role cannot even name an object inside), and three roles may call
`current_student()`, which their policies use.

#### `ingest_writer` (lines 27-31)

- `SELECT, INSERT` on `uploads`, plus `UPDATE (status)`. This is a **column grant**: it
  can mark an upload parsed or failed but cannot change the owner or filename.
- `SELECT, INSERT` on `syllabi`. `SELECT` exists for the student's upload list and for
  `INSERT ... RETURNING` (DV-08).
- `SELECT` on `topics`, needed by the Python code and by the `check_topics` trigger,
  which runs as the caller.
- `USAGE` on the sequence that numbers syllabi.

#### `catalog_admin` (lines 34-36)

Full read and write on `courses`, `prerequisites`, `sections`, `topics`; read, insert
and update (no delete) on `catalog_change_requests`. It cannot read any student table.

#### `indexer` (lines 39-41)

Reads `courses`, `prerequisites`, `syllabi`, `topics`. Reads, inserts and deletes
`chunks` (re-indexing is delete then insert, so no `UPDATE`).

#### `retriever` (lines 44-45)

Reads `chunks`; full access to `memory`, both limited by policies below.

#### `dispatch_rw` (lines 48-52)

The role closest to the AI agent, so look closely. It may `SELECT` the student tables,
the catalog and `system_flags`, and `EXECUTE` the three rule functions. It has **no**
`INSERT`, `UPDATE` or `DELETE` on any table. The "rw" in the name means it can cause
writes, only through functions.

#### `advisor_rw` (lines 55-56)

Reads `petitions`, `students`, `courses`, `syllabi`, `topics`, `advisors`, and executes
only `app_decide_petition`. No transcript access.

#### `audit_append` (lines 59-63)

```sql
GRANT INSERT ON audit_log TO audit_append;
GRANT USAGE ON SEQUENCE audit_log_id_seq TO audit_append;
ALTER FUNCTION audit_chain() SECURITY DEFINER SET search_path = app, public, pg_temp;
```

The writer cannot read, change or delete the log. But the chain trigger must read the
last hash. So the trigger function is switched to `SECURITY DEFINER` and given to
`app_definer`. `public` is in its path for `pgcrypto`.

#### `app_definer` grants and ownership (lines 66-82)

Exactly what the five functions touch:

- Read: `students`, `courses`, `prerequisites`, `transcript`, `holds`, `advisors`.
- `enrollments`: read, insert, delete.
- `sections`: read, and update only `seats_taken` and `capacity`.
- `petitions`: read, insert, and update only the four decision columns.
- Petition sequence, `SELECT` on `audit_log`, `digest()`, and the helper functions.

Then `ALTER FUNCTION ... OWNER TO app_definer` for `app_register`, `app_drop`,
`app_submit_petition`, `app_decide_petition` and `audit_chain`. Without these five lines
the functions would stay owned by the superuser, and any flaw inside them would run with
full power.

#### `flag_admin` (line 85)

`SELECT, UPDATE` on `system_flags`. No insert or delete, so it cannot remove the
kill-switch row. Only the admin endpoint uses it.

#### Enabling RLS (lines 89-97)

Nine tables: `students`, `transcript`, `holds`, `enrollments`, `petitions`, `uploads`,
`syllabi`, `chunks`, `memory`. These are every table with student-owned rows reachable
by a student-facing role.

#### Policies for `dispatch_rw` (lines 100-104)

Five `FOR SELECT` policies, all of the form
`USING (student_id = app.current_student())`: `own_student`, `own_transcript`,
`own_holds`, `own_enrollments`, `own_petitions`. This is why
`_t_get_my_record` in dispatch can write `SELECT course_code, grade FROM transcript`
with no `WHERE` at all.

#### Policies for `ingest_writer` (lines 107-111)

| Policy | Table and action | Clause |
|---|---|---|
| `ingest_uploads_ins` | uploads insert | `WITH CHECK` owner is caller |
| `ingest_uploads_sel` | uploads select | `USING` owner is caller |
| `ingest_uploads_upd` | uploads update | `USING` owner is caller |
| `ingest_syllabi` | syllabi insert | `WITH CHECK` owner is caller |
| `ingest_syllabi_sel` | syllabi select | `USING` owner is caller |

For an update policy with only `USING`, Postgres applies the same test to the new row.

#### Policies for `indexer` (lines 114-115)

`indexer_syllabi` and `indexer_chunks` use `USING (true)`: all rows. The indexer is a
batch job that must embed everyone's syllabus. Because RLS is default-deny, these
policies are needed for it to see anything. Its safety rests on its code copying the
owner from the table row, never from text.

#### Policies for `retriever` (lines 118-121)

```sql
CREATE POLICY retrieve_filter ON chunks FOR SELECT TO retriever
    USING (source = 'catalog' OR owner_student_id = app.current_student());
CREATE POLICY own_memory ON memory FOR ALL TO retriever
    USING (student_id = app.current_student())
    WITH CHECK (student_id = app.current_student());
```

The first is invariant 7 and the main answer to T-06: the filter is part of the vector
query itself. `backend/app/retrieval/retriever.py` writes the same condition in its SQL
as a second layer. The second protects memory for read and write.

#### Policies for `advisor_rw` (lines 124-131)

`advisee_students` shows students whose `advisor_id` equals
`app.current_advisor_id`. `advisee_petitions` and `advisee_syllabi` show rows whose
student is in that same set, using a sub-query on `app.students`. The advisor functions
read the setting inline with `nullif(current_setting(...), '')`, the same fail-closed
trick.

**Security notes**

- Remove `ENABLE ROW LEVEL SECURITY` on a table and its policies do nothing: every role
  with `SELECT` sees every row.
- Remove the `REVOKE` on functions and any role could call `app_decide_petition`.
- If `app.current_student_id` were set from model output, RLS would faithfully serve the
  wrong student. RLS is only as good as the identity fed to it (invariant 3).

**Weak points**

- **The identity setting is self-declared.** Within one `dispatch_rw` session,
  `set_config` can be called again to become another student (reproduced). An SQL
  injection or a compromised backend could do this. The backend process also holds the
  passwords of ten roles, so the role split does not contain a full backend compromise.
- **`catalog_admin` can write the catalog without any change request**, and can edit
  `proposed_by` on a request (the grant covers all columns). The two-admin rule lives in
  Python.
- The catalog apply step in `backend/app/cms/service.py` (`_apply`) deletes and
  re-inserts prerequisites. An upload that omits them (the default is an empty list)
  wipes them, and the grants allow it.
- `sections` has no RLS (it is public catalog data). So the "is this yours?" lookup in
  `_t_send_notification` for a section reference only proves the section exists.
- `ingest_writer` acting as A can insert a syllabus pointing at B's `upload_id`
  (reproduced). The row is owned by A, but it uses up B's one syllabus slot. It needs a
  known random UUID and a backend bug.
- Functions created after line 20 get the default public execute right again. The only
  one, `llm_usage_immutable` in 006, is a trigger function and cannot be called
  directly.
- Line 74 is redundant: `digest()` is already executable by everyone (reproduced).
- `flag_admin` is not listed in contract 1 of `IMPLEMENTATION.md` and I found no entry
  for it in `docs/deviations.md`.

**Check yourself**

1. *`dispatch_rw` runs `SELECT * FROM transcript` with no identity set. Result?* Zero
   rows, no error.
2. *Grant versus policy?* A grant says which tables, columns and actions; a policy says
   which rows. You need both.
3. *Why does the indexer have a `USING (true)` policy?* It must read all syllabi, and
   without a policy RLS would show it none.
4. *Why does `audit_append` not need `SELECT`?* The trigger reads the last hash as
   `app_definer`.

## Migrations: logins, seed loading and operations

### `db/migrations/004_login.sh`

**Owner:** Kareem Rashed · **Controls/threats:** C-04 · **Size:** 18 lines

**What it is for** - Gives each of the eight roles from 003 the right to log in, with a
password taken from an environment variable. Passwords never enter the repository
(rule 1 of `.cursorrules`).

**Connections** -
- Called by: the Postgres image (the file is executable, so it is run).
- Reads: `DB_PASSWORD_<ROLE>`, set in `docker-compose.yml` from the git-ignored `.env`.
- Matching reader: `backend/app/db.py` uses the same variable names.

**Walkthrough**

- Line 4, `set -eu`: stop on any error or unset variable.
- Line 6: loop over the eight role names.
- Lines 7-8: build the variable name in capitals and read it. `|| true` stops a missing
  variable from ending the script.
- Lines 9-14:

```sh
echo "ALTER ROLE :\"role\" LOGIN PASSWORD :'pw';" | \
    psql -v ON_ERROR_STOP=1 -v role="$role" -v pw="$pw" ... -q
```

`:"role"` and `:'pw'` are psql variables that psql quotes for you (as an identifier and
as a string). A password containing a quote cannot change the SQL. The statement is
piped through standard input because psql does not substitute variables in `-c`.

- Lines 15-16: with no password, the role stays `NOLOGIN`. Nobody can use it. This fails
  closed: there is never a default password.

**Security notes** - String-building the SQL would be an injection point. A fallback
password would be a secret in the repository.

**Weak points** - The password is passed to `psql` as a command argument, so it is
visible in the container's process list for a moment during start-up (inferred). The
backend connects without requiring TLS (`db.py` sets no `sslmode`); the traffic relies
on the internal Docker network `net_data`.

**Check yourself** - *What happens if `DB_PASSWORD_INDEXER` is not set?* The role stays
`NOLOGIN` and indexing fails to connect. Nothing else is affected.

### `db/migrations/005_seed.sh`

**Owner:** Kareem Rashed · **Controls/threats:** C-03 style integrity check on data ·
**Size:** 17 lines

**What it is for** - Loads the synthetic seed on first start, but only after checking its
hashes. A damaged or partly edited seed stops the database from initialising.

**Connections** -
- Called by: the Postgres image (executable), after 004.
- Reads: `/seed/SHA256SUMS`, `/seed/seed.sql`, `/seed/topics.json`.
- Writes: all seeded tables, as the superuser (so RLS does not apply).

**Walkthrough**

- Lines 8-11: if `/seed` is not mounted, print a note and exit successfully. The schema
  smoke test relies on this to get an empty database.
- Lines 12-15:

```sh
if ! (cd /seed && sha256sum --check --strict --quiet SHA256SUMS); then
    echo "005_seed: seed files do not match SHA256SUMS, refusing to load" >&2
    exit 1
fi
```

`sha256sum --check` recomputes each listed file's hash. `--strict` also fails on badly
formed lines. A non-zero exit fails the whole initialisation.

- Lines 16-17: run `seed.sql` with `ON_ERROR_STOP=1`.

**Security notes** - Without the check, a silently altered seed (for example a changed
transcript) would load.

**Weak points** - The hash file sits next to the data in the same repository. Someone who
changes both passes this check. The guard against that is the CI test
`tests/unit/test_seed.py`, which regenerates the seed and compares bytes, plus code
review. `manifest.json` is not covered by `SHA256SUMS`.

**Check yourself** - *Is this a signature?* No. It detects change, not who made it.

### `db/migrations/006_ops.sql`

**Owner:** Kareem Rashed (db); the features belong to audit and limits (Mostafa) ·
**Controls/threats:** C-02, C-05, C-13, C-14; T-08, T-09, T-10 · **Size:** 60 lines

**What it is for** - Adds three narrow roles and the `llm_usage` table, a permanent
record of money spent on the model API (DV-11).

**Connections** -
- Used by: `backend/app/audit/verify.py` (`audit_reader`),
  `backend/app/limits/ledger.py` (`spend_ledger`), `mail_mcp/server.py`
  (`mail_reader`).

**Walkthrough**

#### Roles (lines 10-19)

Same pattern as 003: create `audit_reader`, `spend_ledger`, `mail_reader` if missing and
give them schema usage.

#### `audit_reader` (lines 22-24)

`SELECT` on `audit_log` and execute on `audit_payload`. Writing and reading the log are
different roles, so the component that records events cannot read them back, and the
viewer cannot add fake ones. This is **separation of duties**.

#### `llm_usage` (lines 30-42)

| Column | Rule | Meaning |
|---|---|---|
| `id`, `ts` | auto, default now | order and time |
| `bucket` | `dev`, `verify`, `demo`, `e2e`, `eval` | which budget |
| `model` | at most 100 chars | which model |
| `user_id` | at most 32 chars | which person |
| `agent_session` | uuid, may be null | which chat |
| `prompt_tokens`, `completion_tokens` | not negative | usage |
| `cost_usd` | `numeric(12,6)`, not negative | money |

A **token** is the unit a model provider bills by, roughly part of a word. `numeric`
stores money exactly, unlike floating point. The "not negative" checks stop a row that
would lower the running total. Two indexes speed up the sums by bucket and by user/time.

#### `llm_usage_immutable()` and its triggers (lines 44-49)

Raises `E_LEDGER_IMMUTABLE` on update, delete and truncate, the same design as the audit
log. If spend could be rewritten, the ceiling could be reset.

#### `spend_ledger` grants (lines 51-52)

`SELECT, INSERT` and the sequence. `SpendLedger.authorize` sums the rows before a call;
`SpendLedger.record` appends after it.

#### `mail_reader` (lines 56-58)

```sql
GRANT SELECT (student_id, email) ON students TO mail_reader;
GRANT EXECUTE ON FUNCTION current_student() TO mail_reader;
CREATE POLICY mail_recipient ON students FOR SELECT TO mail_reader
    USING (student_id = app.current_student());
```

Two limits together: a column grant (only ID and email, not name or programme) and a row
policy (only one student). The mail server sets that student from the verified **HMAC
capability** (a short-lived message signed with a shared secret key). Even a compromised
mail server query with no identity set returns nothing.

**Security notes** - Removing the column list would expose names and programmes to the
mail container. Removing the policy would let it list all 500 emails at once.

**Weak points** - As in 003, the mail server chooses the setting itself, so a fully
compromised mail container could read emails one at a time by guessing 7-digit IDs.
The ledger limit is checked, then written later, in separate transactions, so parallel
calls can each pass the check (inferred from `ledger.py`).

**Check yourself**

1. *Why is the spend ledger in the database and not in memory?* It survives restarts and
   cannot be rewritten.
2. *What can `mail_reader` read?* The ID and email of the one student it has set.

### `db/migrations/007_login_ops.sh`

**Owner:** Kareem Rashed · **Controls/threats:** C-04 · **Size:** 16 lines

**What it is for** - The same as `004_login.sh`, for the three roles created in 006. It
must be separate because those roles do not exist yet when 004 runs.

**Connections** - Reads `DB_PASSWORD_AUDIT_READER`, `DB_PASSWORD_SPEND_LEDGER`,
`DB_PASSWORD_MAIL_READER`.

**Walkthrough** - Line 4 `set -eu`; lines 6-16 are the same loop as 004 over
`audit_reader`, `spend_ledger`, `mail_reader`, with the same safe quoting and the same
"no password means no login" rule.

**Security notes** - Same as 004.

**Weak points** - Git stores this file as **not executable** (mode 100644), unlike 004
and 005 (100755). The Postgres image therefore **sources** it (runs it inside its own
shell) instead of executing it; the container log says `sourcing`. It still works. The
risk is that its `set -eu` changes the entrypoint's shell, and an `exit` added here later
would stop the entrypoint itself.

**Check yourself** - *Why two login scripts?* Files run in name order, and 006 creates
roles after 004 has already run.

## Seed data

### `db/seed/generate.py`

**Owner:** Kareem Rashed · **Controls/threats:** supports VT tests for C-04 and C-06;
T-06 · **Size:** 735 lines

**What it is for** - Produces all the invented data for NVTU: courses, people,
transcripts, registrations, petitions and syllabus records. It is **deterministic**
(the same input gives the same bytes), so the output can be hashed and checked. Without
it there is nothing to test the rules against, and no safe way to demo without real
personal data.

**Connections** -
- Called by: `make seed`; imported by `tests/unit/test_seed.py`.
- Writes: `db/seed/out/seed.sql`, `topics.json`, `manifest.json`, `SHA256SUMS`.
- Downstream: `005_seed.sh` loads the SQL; `qllm_worker/topics.json` must be a
  byte-identical copy of `topics.json`.
- Uses only the Python standard library.

**Walkthrough**

#### Module docstring and imports (lines 1-30)

States the design: everything invented, `.test` email domain (reserved, so no mail can
reach a real person), one random generator, and output that obeys the database rules.

#### Basic constants (lines 32-46)

- `SEED = 2026`: the starting value of the random generator. Same seed, same sequence.
- `HERE`, `DEFAULT_OUT`: paths relative to the script.
- `TERMS`: seven past terms, `F23` to `F26`. Enrollments are for Spring 2027.
- `MAX_CREDITS = 18`, `PASS_POINTS = 2.0`: mirror the SQL rules.
- `GRADES`: (letter, points, weight). The weight makes good grades common.
- `POINTS`: letter to points lookup.

#### `TOPICS`, `TOPIC_IDS` (lines 50-63)

The 40 topic labels, and IDs `T001`..`T040` built by position. Adding a topic in the
middle would renumber the rest, so add only at the end.

#### `DEPARTMENTS` (lines 67-142)

Seven departments (`CSCE`, `ECEN`, `MATH`, `PHYS`, `MECH`, `BUSN`, `ENGL`), each with a
full name and four lists of course titles, one per level. The total is exactly 200.

#### `ANCHORS`, `ANCHOR_PREREQS` (lines 145-156)

Four courses with fixed codes that the walk-through and tests name: Data Structures
`CSCE-2301`, Operating Systems `CSCE-3104`, Intro to Computer Security `CSCE-3401`, AI
Security `CSCE-4502`. Their prerequisites are fixed too, so random choices cannot change
the story.

#### Section constants (lines 157-162)

`FULL_SECTION = "CSCE-3104-01"` with capacity 20 is the "no free seat" case. `SLOTS` is
15 timetable strings (3 day patterns x 5 times). `CAPACITIES` is the list of sizes.

#### People constants (lines 165-187)

First and last name lists, 12 advisors with departments, `N_STUDENTS = 500`,
`FIRST_ID = 2026001`.

#### `EDGE_CASES` and the named IDs (lines 191-240)

Seven hand-built students. Each has a name, role, year, forced transcript rows, courses
they must never take, and a credit target.

| ID | Case | `app_register` result |
|---|---|---|
| 2026014 | Malek, lacks CSCE-3401 | `E_PREREQ` |
| 2026002 | Nour, the "other student", 2 syllabi | (isolation tests) |
| 2026491 | passed Data Structures with D | `E_PREREQ` |
| 2026492 | active financial hold | `E_HOLD` |
| 2026493 | exactly 18 credits | `E_CREDITS` |
| 2026494 | eligible, but section is full | `E_SEATS` |
| 2026495 | approved prerequisite waiver | `OK` |

#### `EXTERNAL_COURSES`, `JUSTIFICATIONS`, `ADVISOR_NOTES` (lines 242-265)

Twelve outside courses with the topics each may cover, one justification sentence per
petition kind, and one note per decision. All benign: hostile "canary" texts are not part
of the seed.

#### Dataclasses (lines 269-314)

`Course`, `Section`, `Student`, `Dataset` are simple record types. The one method,
`Student.passed()` (lines 301-302), returns the set of course codes passed with at least
2.0 and not withdrawn. It matches the SQL prerequisite rule.

#### `credit_count` (lines 317-322)

Labs, workshops and seminars are 1 credit. About half of MATH and PHYS courses are 4.
Everything else is 3.

#### `make_catalog` (lines 325-365)

1. Lines 328-342: walk departments and levels. Use the anchor code if there is one,
   otherwise generate codes until one is unused. A course is `restricted` if its title
   contains "Senior Project", "Capstone" or "Research Project" (8 courses).
2. Lines 344-357: assign prerequisites. Anchors get theirs. Others at level 2 or above
   get 0, 1 or 2 courses (weights 20/55/25) from the **level below in the same
   department**; some level-2 technical courses also need Calculus I. Because a
   prerequisite is always lower, there can be no loop.
3. Lines 358-364: write a description that lists the prerequisites. This text is later
   embedded for search.

#### `make_sections` (lines 368-378)

One to three sections per course; level-1 courses tend to get more. `CSCE-3104` and
`CSCE-4502` always get two, so a student blocked by the full section has an alternative.

#### `pick_grade` (lines 381-382)

A weighted random grade.

#### `build_history` (lines 385-412)

Builds a transcript term by term. The number of terms depends on the year
(`2 * year - 1`). Each term it takes forced rows first, then adds courses up to a target
of 12 to 17 credits. A course is a candidate only if it is not already passed, not
forbidden, not restricted, within the level reached, fits under 18, and **all its
prerequisites are already passed**. Own-department courses are weighted highest. `passed`
is computed at the start of the term, so two courses in one term cannot unlock each
other.

#### `eligible_sections` (lines 415-422)

Sections a student could register for now: free seat, not passed, not already enrolled
in that course, not forbidden, not restricted, prerequisites passed.

#### `current_credits` (lines 425-426)

Sums credits of enrolled sections. `rsplit("-", 1)[0]` cuts the section number off to get
the course code.

#### `enroll` (lines 429-461)

Picks sections until the load is within `[lo, hi]`. Random picking can get stuck, so it
tries up to 50 times and keeps the best. `hi == 0` (the held student) means no
enrollments. Only the final choice updates the seat counters.

#### `make_dataset` (lines 464-560)

The whole build, in order. **The order matters**: every random call advances the same
generator, so inserting a new random call changes everything after it.

1. Lines 465-472: one `random.Random(seed)`, catalog, sections, advisors by department.
2. Lines 474-492: 500 students. Edge cases use their fixed data and advisor `ADV001`.
3. Lines 494-501: one forced hold plus 25 random ones, about 80% active.
4. Lines 503-512: fill the full section with eligible students first.
5. Lines 514-524: register everyone else not on hold; ordinary students 65% of the time,
   9 to 15 credits.
6. Lines 526-547: petition 1 is the approved waiver for 2026495. Then 30 students get one
   or two petitions each, mostly open.
7. Lines 549-558: 25 uploads and syllabi; the first two belong to 2026002. The UUIDs are
   built from the seeded generator, so they are repeatable (and predictable, which is
   fine only for fake data).

#### `check` (lines 563-618)

Refuses to write bad data. It asserts the totals; prerequisites at lower levels; no
duplicate course, no one over 18, no one enrolled while on hold, every enrollment's
prerequisites passed, and seat counters equal to real enrollments. The inner function
`can_register` (lines 589-599) is a Python copy of the order of checks in
`app_register`, used to assert each edge case gives its expected code. Lines 612-618
check the petition status rule, the cap of 3 open, and that Nour owns exactly 2 uploads.

#### `q` (lines 622-634)

Turns a Python value into a SQL literal. `None` to `NULL`; booleans (checked before
integers, since Python treats `True` as an int); numbers; lists to a `text[]` array;
strings in quotes with each `'` doubled. This is string-built SQL, which the project
forbids for the application. It is acceptable here only because every value comes from
constants in this file, never from a user.

#### `insert` (lines 637-644)

Builds multi-row `INSERT` statements, 200 rows each. Returns empty text for no rows.

#### `render_sql` (lines 647-684)

Writes a header, `\set ON_ERROR_STOP on`, one transaction, and the inserts in **foreign
key order** (topics, courses, prerequisites, sections, advisors, students, transcript,
holds, enrollments, petitions, uploads, syllabi). Emails are built here. All timestamps
are written explicitly, because `now()` would differ on each load. Lines 678-681 call
`setval` to move the ID counters past the explicitly inserted IDs; otherwise the next
petition would try to reuse ID 1 and fail.

#### `counts`, `sha256` (lines 687-699)

Row counts for the manifest, and a SHA-256 helper.

#### `write` (lines 702-723)

Build, `check`, render `seed.sql` and `topics.json`, build `manifest.json` (including the
generator's own hash), then `SHA256SUMS` in the format `sha256sum` understands (the
database image has no JSON tool). Writes the files and returns them.

#### `main` and the entry guard (lines 726-735)

Parses `--out`, writes, prints counts.

**Security notes**

- No real data means no privacy incident if the demo leaks.
- `.test` addresses mean the mail feature cannot contact a real person.
- Determinism is what makes the hash check and the CI comparison meaningful.

**Weak points**

- `check()` uses `assert`. Running `python -O` removes all asserts, so the "fail closed"
  check would silently do nothing.
- The generator never gives a student a restricted course, so no test would notice that
  the database does not enforce `restricted`.
- Transcript terms and enrollment rules are modelled, not timetable clashes.

**Check yourself**

1. *Why must the generator not use the clock?* The output would change on every run and
   the hashes would never match.
2. *Why check rules in the generator when the database has them?* The seed inserts rows
   directly as superuser, so `app_register` never runs on it.
3. *What are the `setval` lines for?* To stop new rows colliding with seeded IDs.

### `db/seed/README.md`

**Owner:** Kareem Rashed · **Controls/threats:** data provenance for the system card ·
**Size:** 95 lines

**What it is for** - Explains where the seed comes from and how it is verified. It is
also the data provenance section of the system card.

**Connections** - Describes `generate.py`, `out/`, `005_seed.sh`,
`tests/unit/test_seed.py`, `db/tests/rls.sql`.

**Walkthrough**

- Lines 1-10: nothing real; random names; `.test` emails.
- Lines 12-36: row counts per table and the rules the data obeys.
- Lines 38-50: the edge-case students and their expected results; `ADV001` advises all.
- Lines 52-63: the four integrity steps: deterministic, manifest, verified before load,
  checked in CI.
- Lines 65-80: `make seed`, `make db-test`, and `docker compose down -v` to reload.
- Lines 82-95: what the isolation tests prove, and the two intended cross-student
  accesses.

**Security notes** - The claim "the seed is never loaded if tampered" holds for a change
to the data files without matching hashes. It does not cover someone changing data and
hashes together; that is what CI and review are for.

### `db/seed/out/seed.sql`

**Owner:** Kareem Rashed (generated) · **Controls/threats:** test data ·
**Size:** 13856 lines

**What it is for** - The generated data itself. Do not edit by hand.

**Connections** - Loaded by `005_seed.sh`; compared byte for byte by
`tests/unit/test_seed.py`.

**Walkthrough** - Lines 1-3 header; lines 5-7 stop-on-error, `BEGIN`, search path. Then
batched inserts starting at: topics (9), courses (50), prerequisites (251), sections
(412), advisors (779), students (792), transcript (1295), holds (12142), enrollments
(12169), petitions (13757), uploads (13799), syllabi (13825). Lines 13852-13855 reset
three sequences, line 13856 commits.

| Table | Rows | Table | Rows |
|---|---|---|---|
| topics | 40 | transcript | 10,793 |
| courses | 200 | holds | 26 |
| prerequisites | 160 | enrollments | 1,580 |
| sections | 365 | petitions | 41 |
| advisors | 12 | uploads | 25 |
| students | 500 | syllabi | 25 |

There are no `chunks`, `memory`, `audit_log` or `llm_usage` rows. The vector index is
built later with `make index`.

**Security notes** - It contains no passwords or keys.

### `db/seed/out/topics.json`

**Owner:** Kareem Rashed (generated) · **Controls/threats:** C-08, contract 5 ·
**Size:** 42 lines

**What it is for** - The 40 topic IDs and labels as JSON, for the quarantined worker,
which has no database access.

**Connections** - Copied to `qllm_worker/topics.json`;
`test_worker_topic_list_is_identical_to_the_seed` fails if the copies differ. It is
listed in `SHA256SUMS`.

**Walkthrough** - One object mapping `"T001"` to `"Cryptography basics"` through
`"T040"` to `"Cloud computing"`.

### `db/seed/out/manifest.json`

**Owner:** Kareem Rashed (generated) · **Controls/threats:** integrity record ·
**Size:** 32 lines

**What it is for** - A human-readable record of how the output was made.

**Connections** - Read by `test_manifest_matches_generator_and_files`.

**Walkthrough** - `generator` (script path), `generator_sha256`, `seed` (2026), `files`
(hash of `seed.sql` and `topics.json`), `counts` (rows per table), `edge_cases` (ID to
purpose).

### `db/seed/out/SHA256SUMS`

**Owner:** Kareem Rashed (generated) · **Controls/threats:** integrity check ·
**Size:** 2 lines

**What it is for** - The two lines `sha256sum --check` reads before seeding: one hash for
`seed.sql`, one for `topics.json`. Both matched the committed files when this chapter was
written.

## Tests

### `db/tests/run_smoke.sh`

**Owner:** Kareem Rashed · **Controls/threats:** VT harness for C-04, C-06 ·
**Size:** 26 lines

**What it is for** - Starts a disposable database, applies the real migrations, runs one
SQL test file and removes the container. So the tests exercise the same SQL that
production start-up runs.

**Connections** -
- Called by: `make db-test` (twice) and `.github/workflows/ci.yml` (lines 166 and 168).
- Mounts: `db/migrations`, `db/tests`, optionally `db/seed/out`.

**Walkthrough**

- Line 5, `set -euo pipefail`: stop on errors, unset variables, and failures inside a
  pipe.
- Line 6: move to the repository root.
- Lines 7-9: first argument is the test file (default `smoke.sql`); `--seed` adds the
  seed mount.
- Line 10: the image is pinned by **digest** (the hash of the image contents), the same
  one Compose uses (C-03).
- Lines 11-16:

```sh
docker run -d --rm --name "$NAME" --network none \
    -e POSTGRES_PASSWORD=smoke-only -e POSTGRES_DB=uniguide \
```

`--network none` means the container cannot be reached or reach out. The password is a
throwaway value for a throwaway container. Mounts are read-only. `$$` makes the name
unique.

- Line 17: a `trap` removes the container however the script ends.
- Lines 19-24: wait (up to 120 seconds) for "init process complete", then for
  `pg_isready`. The image restarts the server once, so checking readiness too early would
  hit the temporary server.
- Line 26: run the test with `psql`, discard query output and tidy the `NOTICE` lines.

**Security notes** - Tests never touch your development database.

**Weak points** - No component role gets a password here, so the tests switch roles with
`SET ROLE`. The login path itself is not tested by these files.

### `db/tests/smoke.sql`

**Owner:** Kareem Rashed · **Controls/threats:** C-02, C-04, C-05, C-06, C-13, C-14;
T-01, T-02, T-06, T-08, T-09, T-11, T-18 · **Size:** 168 lines

**What it is for** - Checks each protection on a small hand-made data set in an empty
database. Any failed assertion stops with an error.

**Connections** - Run by `run_smoke.sh`; exercises migrations 001-007.

**Walkthrough**

- Lines 6-7: stop on first error; set the search path.
- Lines 9-30, fixtures: 1 advisor, 7 courses, one prerequisite, 7 sections, 3 students
  (Malek, "Other", "Held"), one transcript row, one hold, one topic, 3 chunks including
  one with the marker `CANARY-T06` (a **canary** is a recognisable string that must
  never show up).
- Lines 32-36, `pg_temp.expect(label, got, want)`: raises `FAIL` if they differ, else
  prints `pass`. `IS DISTINCT FROM` treats null as a comparable value.
- Lines 39-43: as `dispatch_rw` for Malek, one student row visible and no classmate
  transcript.
- Lines 46-55: missing prerequisite; success; duplicate; SQL metacharacters; then three
  4-credit courses and a fourth that would make 19 (`E_CREDITS`); drop; drop again.
- Lines 57-66: direct insert into `enrollments` and direct update of `seats_taken` must
  raise `insufficient_privilege`. The pattern: try it, `RAISE FAIL` if it worked, catch
  only the expected error.
- Lines 69-73: three petitions succeed, the fourth hits the cap, a made-up kind is
  invalid.
- Lines 76-80: held student gets `E_HOLD`; empty identity gets `E_AUTH`.
- Lines 83-95: advisor sees 3 petitions, approves the waiver; another advisor "cannot
  decide"; the student can now register.
- Lines 98-102: the retriever sees 2 chunks and not the canary.
- Lines 106-115: as `audit_append`, insert two rows; update is refused.
- Lines 116-120: as superuser, delete is still refused, by the trigger.
- Lines 121-125: recompute every hash and compare each `prev_hash` with the previous
  row's hash (`lag` is "the value in the row before").
- Lines 128-134: `audit_reader` can read two rows and cannot insert.
- Lines 137-151: ledger insert and sum; update refused; negative cost refused with
  `check_violation`.
- Lines 154-164: `mail_reader` sees only Malek's email, cannot read `name`, and sees
  nothing without identity.
- Lines 167-168: print `ALL SMOKE TESTS PASSED`.

**Security notes** - Each test is the proof you can show for a control. Both test files
passed when run for this chapter.

**Weak points**

- **The "other advisor cannot decide" test (lines 88-90) proves nothing.** The sub-query
  `SELECT min(petition_id)` runs under ADV999's RLS, finds no rows and passes `NULL`.
  The function returns `E_NOT_FOUND` for a null ID. I removed `AND s.advisor_id = aid`
  from a scratch copy of `002_rules.sql` and **all smoke tests still passed**. The fix is
  to capture a real petition ID as superuser first and pass that number.
- The chain test uses one session, so it cannot see the concurrent-writer defect.
- Neither SQL test file covers `E_PETITION_RATE`, registering under a `closed_section`
  or `overload` approval, `TRUNCATE` on either log, or the `check_topics` rejection.

**Check yourself**

1. *Why catch `insufficient_privilege` and not any error?* Another error (a typo, a
   constraint) would otherwise count as a pass.
2. *Why delete as superuser?* To show the trigger holds even where grants do not apply.

### `db/tests/rls.sql`

**Owner:** Kareem Rashed · **Controls/threats:** C-04, C-06; T-02, T-06 ·
**Size:** 171 lines

**What it is for** - The isolation test on the full seeded database. The acceptance rule:
with identity A set, no role can read or write B's rows, except on purpose. A is 2026014
(Malek) and B is 2026002 (Nour).

**Connections** - `make db-test` runs `run_smoke.sh rls.sql --seed`.

**Walkthrough**

- Lines 10-11: stop on error; search path.
- Lines 13-17, `pg_temp.expect`: as in smoke.
- Lines 21-27, `pg_temp.denied(label, stmt)`: runs a statement and passes only if it
  raises `insufficient_privilege`.
- Lines 30-36, `pg_temp.rows_changed(stmt)`: returns how many rows a write touched. RLS
  hides rows from updates silently, so "0 rows" is the evidence.
- Lines 39-51: seed sanity: 200 courses, 500 students, 25 syllabi, 40 topics, seat
  counters match, nobody over 18, every email ends `.test`.
- Lines 54-60: add 3 chunks and 2 memory rows, because the seed has none.
- Lines 63-64: record the correct answers as superuser, using `\gset` (save a query
  result into a psql variable).
- Lines 67-90, `dispatch_rw`: exactly one student; own transcript complete; nothing of
  others; cannot insert transcript, change an email, delete petitions, read uploads or
  chunks; with empty identity sees nothing.
- Lines 93-106, `retriever`: 2 chunks, no canary; own memory only; cannot insert as B;
  update of B touches 0 rows; cannot read students; no identity means catalog only.
- Lines 109-124, `ingest_writer`: sees none of the seeded uploads as A; cannot create an
  upload or syllabus owned by B; B sees exactly 2 and 2; A's update of B changes 0 rows.
- Lines 127-142, `advisor_rw`: exactly own advisees; no other petitions or syllabi; no
  direct petition update; no transcripts; ADV004 cannot see Malek; empty identity sees
  nothing.
- Lines 145-155: `indexer` reads all 25 syllabi (intended) but no students or
  transcripts; `catalog_admin` cannot read students; `audit_append` cannot read the log.
- Lines 158-170: each edge-case student calls `app_register` and gets the expected code.

**Security notes** - This file is the strongest evidence for the T-02 and T-06 answers.
A positive check (B sees 2) sits next to the negative ones, so "nobody sees anything"
cannot pass as isolation.

**Weak points**

- `app_drop`, `app_submit_petition` and `app_decide_petition` are not tried across
  students here.
- `flag_admin`, `audit_reader`, `spend_ledger` and `mail_reader` are not covered here
  (the last three are covered in `smoke.sql`; `flag_admin` is in neither).
- No test covers a hostile `set_config` change of identity, which would succeed.

**Check yourself**

1. *What does "update of B's memory touches 0 rows" prove?* RLS hid B's row from the
   update even though the role has `UPDATE` on the table.
2. *Why compute expected counts before `SET ROLE`?* After switching, the role only sees
   filtered rows, so it could not provide an independent answer.

## What to say in the exam

- **Defence in depth.** Guard in Python, rules in SQL functions, table constraints,
  grants, RLS. Name one attack each layer stops.
- **Fail closed.** No identity means no rows; no password means no login; a bad seed
  hash means no database; an unreadable kill-switch row means ON.
- **Honest limits.** The database believes the backend about who is calling. The audit
  chain has a concurrency defect. A `closed_section` approval leaves an extra seat. One
  advisor test would not catch a missing check.
