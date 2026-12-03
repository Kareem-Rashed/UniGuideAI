# Dependency admission log (3-point rule, brief §5.5 Part B)

Every **new** dependency (not already in the M1 inventory SC-01–SC-31) needs a row here before it merges:
(1) it exists, (2) it is exactly the intended package, (3) its maintainer history is credible.

| Date | Package + version | Ecosystem | Suggested by AI? | (1) Exists | (2) Intended name | (3) Maintainer history | Decision | Checked by |
|---|---|---|---|---|---|---|---|---|
| 2026-12-03 | PyJWT 2.15.1 (first admitted at 2.10.1, bumped same day: SF-13) | PyPI | Yes (Claude Code, during scaffold) | pypi.org/project/PyJWT | Import name `jwt`; PyPI name `PyJWT` (not `jwt`, `pyjwt2`, `python-jwt`, which are different projects). Source github.com/jpadilla/pyjwt | Maintained by José Padilla since 2014; >10 years of releases; widely depended on | Admit; hash-pinned in backend/requirements.lock | Kareem |
| 2026-12-03 | psycopg[binary] 3.2.3 | PyPI | No (M1 SC-19 lists psycopg 3.2.3 as transitive; now direct) | pypi.org/project/psycopg | `psycopg` (v3), not `psycopg2` and not look-alikes | Daniele Varrazzo, official PostgreSQL adapter since 2010 | Admit | Kareem |
| 2026-12-03 | pytest 9.2.0 (dev only; 8.3.3 had PYSEC-2026-1845, SF-16) | PyPI | No | pypi.org/project/pytest | `pytest` (not `py-test`, `pytest-runner`) | pytest-dev organization, since 2004 | Admit (dev-requirements) | Kareem |
| 2026-12-03 | typescript 5.6.3 (dev) | npm | No | npmjs.com/package/typescript, first published 2012 | `typescript` exactly | Microsoft, github.com/microsoft/TypeScript | Admit | Kareem |
| 2026-12-03 | @types/node 20.17.6, @types/react 18.3.12, @types/react-dom 18.3.1 (dev) | npm | No | npmjs.com, `@types` scope | `@types/` scope is DefinitelyTyped's official scope (not `types-node` etc.) | DefinitelyTyped (Microsoft-run), since 2016 | Admit | Kareem |
| 2026-12-03 | uv 0.11.28 (build tool, not shipped) | Homebrew / Astral | No | github.com/astral-sh/uv | `uv` by Astral | Astral (Ruff authors), active since 2024 | Admit as lockfile tool; add to inventory (CI/build tools) | Kareem |
