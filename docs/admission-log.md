# Dependency admission log (3-point rule, brief §5.5 Part B)

Every **new** dependency (not already in the M1 inventory SC-01–SC-31) needs a row here before it merges:
(1) it exists, (2) it is exactly the intended package, (3) its maintainer history is credible.

| Date | Package + version | Ecosystem | Suggested by AI? | (1) Exists | (2) Intended name | (3) Maintainer history | Decision | Checked by |
|---|---|---|---|---|---|---|---|---|
| 2026-12-03 | PyJWT 2.10.1 | PyPI | Yes (Claude Code, during scaffold) | pypi.org/project/PyJWT, release 2.10.1 published Nov 2024 | Import name `jwt`; PyPI name `PyJWT` (not `jwt`, `pyjwt2`, `python-jwt`, which are different projects). Source github.com/jpadilla/pyjwt | Maintained by José Padilla since 2014; >10 years of releases; widely depended on | Admit; hash-pinned in backend/requirements.lock | Kareem |
| 2026-12-03 | psycopg[binary] 3.2.3 | PyPI | No (M1 SC-19 lists psycopg 3.2.3 as transitive; now direct) | pypi.org/project/psycopg | `psycopg` (v3), not `psycopg2` and not look-alikes | Daniele Varrazzo, official PostgreSQL adapter since 2010 | Admit | Kareem |
| 2026-12-03 | pytest 8.3.3 (dev only) | PyPI | No | pypi.org/project/pytest | `pytest` (not `py-test`, `pytest-runner`) | pytest-dev organization, since 2004 | Admit (dev-requirements) | Kareem |
