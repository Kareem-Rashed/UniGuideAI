## What and why

<!-- One module per PR. Name the control(s) and threat(s): e.g. "C-10 for T-01, T-04" -->
Controls / threats:

## Checklist (IMPLEMENTATION.md §12)
- [ ] Implements a named control, within the §2 invariants
- [ ] Unit tests pass; a verification test exists for any Critical/High control touched
- [ ] No new unpinned dependency
- [ ] No secret, real data or model weight committed
- [ ] LLM calls go through `backend/app/llm/`; tests run in replay/stub
- [ ] Audit rows written + kill switch checked before any new side effect
- [ ] Traceability matrix row / docs updated

## New dependencies (3-point admission rule — fill in for every new package)
| Package + version | (1) Exists on registry | (2) Exact intended name | (3) Maintainer history | Suggested by an AI assistant? |
|---|---|---|---|---|

Also add the entry to `docs/admission-log.md`.

## AI assistance
- Assistant(s) used:
- What it could read / write / execute:
- Human reviewer:
