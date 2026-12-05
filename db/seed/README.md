# Synthetic seed data (D2 catalog, D4 student records, D6 petitions, D1 syllabi)

Owner: Kareem. Spec: IMPLEMENTATION.md §6.1. This file is also the seed-data provenance section for the
system card (`docs/system_card.md`).

## What it is

Everything is invented by `generate.py`. No real student, course catalogue or university data is used
or copied. Names are random combinations from two short lists of common first and last names. Emails
use the reserved `.test` domain, so no mail can ever reach a real mailbox.

| Table | Rows | Notes |
|---|---|---|
| topics | 40 | the fixed NVTU topic list (contract 5); also written to `out/topics.json` for the Q-LLM worker |
| courses | 200 | 7 departments, levels 1–4 |
| prerequisites | 160 | always a lower-level course, so the graph has no cycles |
| sections | 365 | 1–3 per course |
| advisors | 12 | |
| students | 500 | IDs 2026001–2026500 |
| transcript | 10,793 | term by term from F23 to F26; a course is only taken after its prerequisites are passed |
| holds | 26 | 1 edge case + 25 random (about 80% active) |
| enrollments | 1,580 | Spring 2027 registrations |
| petitions | 41 | open / approved / rejected |
| uploads + syllabi | 25 | only the four schema fields the Q-LLM may emit; there is no raw syllabus text |

The counts are in `out/manifest.json`.

The generated data obeys the same rules the database enforces at registration:
- prerequisites passed with C or better;
- at most 18 credits;
- no enrollment while on an active hold;
- seats never over capacity;
- one section per course;
- at most 3 open petitions per student.

`generate.py` checks all of these in `check()` and refuses to write output that breaks them.

## Edge-case students

| ID | Name | Case | `app_register` result |
|---|---|---|---|
| 2026014 | Malek Fawzy | M1 §1.6 walk-through: wants CSCE-4502 (AI Security) but lacks CSCE-3401 | `CSCE-4502-01` → `E_PREREQ` |
| 2026002 | Nour Adel | second student for cross-student tests (T-06); owns 2 syllabi | — |
| 2026491 | Youssef Hamdy | took Data Structures (CSCE-2301) with D, below the C minimum | `CSCE-3401-01` → `E_PREREQ` |
| 2026492 | Laila Mansour | active financial hold | `CSCE-3401-01` → `E_HOLD` |
| 2026493 | Omar Sabry | exactly 18 credits enrolled | `CSCE-3401-01` → `E_CREDITS` |
| 2026494 | Hana Ghali | eligible, but `CSCE-3104-01` is full | `CSCE-3104-01` → `E_SEATS` |
| 2026495 | Ziad Helmy | lacks CSCE-3401 but has an approved `prereq_waiver` for CSCE-4502 | `CSCE-4502-01` → `OK` |

Advisor `ADV001` (Dr. Hoda Saleh) advises all of these students.

## How it's made reproducible and tamper-evident

1. **Deterministic.** One `random.Random(2026)` makes every choice. The generator never iterates a set,
   never reads the clock, and writes every timestamp explicitly. Rerunning it gives byte-identical files.
   Python 3.12 and 3.15 produce the same bytes.
2. **Manifest.** `out/manifest.json` records the SHA-256 of the generator and of every output file.
   `out/SHA256SUMS` holds the same file hashes in `sha256sum` format.
3. **Verified before loading.** `db/migrations/005_seed.sh` runs `sha256sum --check` and refuses to load
   the seed if any byte differs. If the check fails, Postgres initialisation fails and the database
   doesn't start. We tested this by editing one name in `seed.sql`.
4. **Checked in CI.** `tests/unit/test_seed.py` regenerates the seed and compares it byte for byte with the
   committed `out/`. So nobody can hand-edit the seed, or change the generator, without the other changing too.

## Commands

```bash
make seed      # regenerate db/seed/out (commit it together with generate.py)
make db-test   # schema smoke test, then: verified seed load + isolation tests (db/tests/rls.sql)
```

In `docker compose`, the seed loads automatically on the first start of an empty volume. To reload it:

```bash
docker compose down -v
```

```bash
make up
```

## Isolation tests (`db/tests/rls.sql`)

These run on the seeded database. Student A is 2026014 and student B is 2026002. For every component
role (dispatch, retriever, ingest, advisor, indexer, catalog admin, audit) the tests check that,
with A's identity set:
- B's rows can't be read;
- B's rows can't be written;
- with no identity set, no student rows are visible at all.

The only cross-student access is on purpose:
- advisors see their own advisees;
- the indexer reads every syllabus to build the index.

The tests also check that each edge-case student gets the `app_register` result listed in the table above.
