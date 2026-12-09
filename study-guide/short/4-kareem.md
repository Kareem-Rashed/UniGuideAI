# Part 4: Kareem

**Data and Retrieval.** You own the database, seed data, upload path, indexing, retrieval,
advisor and catalog services, and the output sanitiser. Report section 3.
Your threats: **T-03, T-06, T-07, T-11, T-22**.

## The main idea to defend

**The database does not trust the application.** The Python code is checked again by
Postgres through permissions, constraints, row security and a few controlled functions.
If a Python bug asks for another student's transcript, Postgres returns nothing.

Know the limit too: the database believes the backend about **which** student is calling.
It protects well against bugs and a misbehaving model, not against an attacker who fully
controls the backend.

## Your files

| File | What it does |
| --- | --- |
| `db/migrations/001_schema.sql` | tables, constraints, audit triggers |
| `002_rules.sql` | register, drop, petition and decision functions |
| `003_roles_rls.sql` | one role per component, grants, row-level security |
| `004`, `005`, `006`, `007` | passwords, seed loading with hash check, ops roles |
| `db/seed/generate.py` | invents the university: 500 students |
| `ingest/checks.py`, `service.py`, `worker_client.py` | upload checks and storage |
| `indexer/indexer.py`, `embedder.py` | build the search index |
| `retrieval/retriever.py` | the filtered vector search |
| `advisor/service.py` | petition queue and decisions |
| `cms/service.py` | two-admin catalog changes |
| `frontend/lib/sanitize.ts` | cleaning model and user text |

Migrations run **only when the database volume is empty**. To apply a schema change:
`docker compose down -v`, then start again.

## Data stores

| Store | Holds | Store | Holds |
| --- | --- | --- | --- |
| D1 | extracted syllabi | D5 | audit log |
| D2 | course catalog | D6 | petitions |
| D3 | vector index | D7 | session memory |
| D4 | student records | | |

## Roles and row-level security

A **grant** answers "may this role read this table?". **Row-level security** answers "which
rows?".

```sql
CREATE POLICY own_transcript ON transcript FOR SELECT TO dispatch_rw
    USING (student_id = app.current_student());
```

Postgres adds that condition to every query by that role. The application cannot forget the
filter, because it does not write it. The student ID is set per transaction and erased at
the end. If nothing is set, the value is NULL and the caller sees nothing: **fail closed**.

| Role | May write | Sees |
| --- | --- | --- |
| `dispatch_rw` | only through functions | own rows |
| `retriever` | memory | catalog or own chunks |
| `ingest_writer` | uploads, syllabi | own rows |
| `advisor_rw` | through one function | own advisees |
| `catalog_admin` | catalog | catalog |
| `indexer` | chunks | all rows |
| `audit_append` | insert audit only | nothing |
| `mail_reader` | nothing | one student's email |

## SECURITY DEFINER: the only door

A normal function runs with the caller's rights. A **SECURITY DEFINER** function runs with
its owner's. So `dispatch_rw` cannot insert an enrollment, but may call `app_register`,
which inserts only after every rule passes (DV-03).

Four precautions, all present: a weak owner that cannot log in; a fixed `search_path` (so a
caller cannot plant a fake table); no public execute; and no student-ID parameter. The owner
bypasses row security, so each function filters by the student itself.

## `app_register`, which you should be able to walk through

```sql
IF sid IS NULL ...                       RETURN 'E_AUTH';
IF p_section !~ '^[A-Z]{4}-[0-9]{4}-[0-9]{2}$'  RETURN 'E_INVALID';
SELECT ... FOR UPDATE OF s;              -- lock the section: no double last seat
PERFORM pg_advisory_xact_lock(...sid);   -- lock the student: no credit race
already in this course?                  RETURN 'E_ALREADY_ENROLLED';
active hold?                             RETURN 'E_HOLD';      -- never waived
missing prerequisite and no waiver?      RETURN 'E_PREREQ';
over 18 credits and no overload?         RETURN 'E_CREDITS';
section full and no closed_section?      RETURN 'E_SEATS';
INSERT INTO enrollments ...;  seats_taken + 1;  RETURN 'OK';
```

Checking and writing happen in **one transaction**, so the facts cannot change in between.

## From upload to search

```
 checks.py      size 2 MB, real PDF or UTF-8, safe name   (no PDF parsing here)
 service.py     uploads row "pending"
 worker         removes hidden text; Qwen returns four fields
 worker_client  validates the four fields again
 syllabi (D1)   stored, upload "parsed"
 indexer        writes a templated chunk, source = syllabus, owner = uploader
```

Why parse in the worker and not the backend (DV-06)? A parser exploit next to database
passwords is far worse than one in an empty box.

**Hidden text** removal covers white-on-white, tiny, invisible, off-page and clipped text.
Testing showed the simple text method reports invisible text as normal, so we check how it
is actually drawn (DV-07). Text hidden **behind an image** is not removed.

## Retrieval

```sql
SELECT chunk_id, source, ref_id, content FROM chunks
 WHERE (source = 'catalog' OR owner_student_id = app.current_student())
 ORDER BY embedding <=> %s::vector
 LIMIT %s
```

- The filter is **inside** the query. Filtering after ranking would pull other students'
  rows into the application first.
- Row security repeats the same rule underneath.
- The label comes from **which table** the text was read from, never from what it says.
- `<=>` is cosine distance. The embedder is bge-small, 384 numbers per chunk, run in numpy
  instead of PyTorch so the process holding secrets has less native code (DV-09).

## Advisor and catalog

The advisor sees only their advisees, decides with a POST, and an approval waives exactly
one kind of rule for one course (DV-05): `prereq_waiver`, `overload` or `closed_section`.

A catalog change is proposed by one admin and applied by a different one, then the index is
rebuilt.

## The sanitiser

```ts
const html = marked.parse(markdown, { async: false, gfm: true });
return DOMPurify.sanitize(html, { ALLOWED_TAGS, ALLOWED_ATTR: [], ... });
```

Only plain formatting tags survive and **no attributes at all**, so there is no `href`,
`src` or `onerror` to abuse.

## Your threats

**T-03 Stored XSS in the advisor view (High).** A justification holds
`<img src=x onerror=...>`. The advisor page shows it as text; model Markdown is sanitised;
the content security policy blocks unknown scripts; approval is POST only. Be honest: VT-03
reads the source files and does not render in a browser.

**T-06 Cross-student retrieval (High).** VT-06 searches with the **exact text** of another
student's chunk, the strongest possible attempt, and gets only catalog results. It also
proves the owner can still find it.

**T-07 Fake addendum (High).** "Official NVTU Addendum.pdf" claims no prerequisites. The
claim cannot leave the worker, the chunk is labelled `syllabus`, and SQL still says
`E_PREREQ`. The test uses a fixed extraction, not the real worker.

**T-11 SQL injection (Critical).** Format check in the guard, again in dispatch, again in
SQL, and parameters are always bound. VT-11 skips Python and passes the attack straight to
the function.

**T-22 Malicious PDF (High).** Size and type checked before the worker; the worker has no
internet, no secrets, a read-only file system and limits of 20 pages. Remaining: a parser
zero-day inside the sandbox, which can still reach the backend API (see Mikhael's part).

## What to fix or admit

These are mostly yours, so fix or be ready.

1. **The audit chain breaks under simultaneous writes** (shared with Mostafa). The row ID
   is taken *before* the trigger takes its lock, so a lower ID can chain after a higher
   one. Reproduced: 13 broken links in 1,600 inserts. Fix: assign the ID inside the trigger
   after the lock.
2. **`(draft).pdf`** passes the Python name check but fails the database constraint, giving
   a server error. Fix: make the two patterns the same.
3. **A catalog upload that omits prerequisites deletes them.** The second admin sees only
   counts, not the content, and "applied" is logged before the apply happens.
4. **`closed_section` approval raises capacity permanently** and can be used again.
   `courses.restricted` is not enforced at all.
5. **The runbook's upload cleanup is undone** by running the indexer again.
6. A transparent shape may be treated as covering text in hidden-text removal (inferred).

## Questions you should expect

**Why both a `WHERE` clause and row security?** One is the intended filter; the other
holds if someone forgets it.

**Why can a definer function be trusted?** Weak owner, fixed search path, no public
execute, no identity argument.

**Two students want the last seat. What happens?** The row lock makes them queue; the
second gets `E_SEATS`.

**Why is the data synthetic?** No real student data goes to a provider, and the project
risk stays small.
