# AI-assisted development policy (brief §4, §5.3 item 5; Report §5)

AI coding assistants are part of our attack surface (T-12 slopsquatting, poisoned rules files, over-broad
tool permissions). This is what we used, what each could touch, and how its output was reviewed.

## Tools and scope

| Tool | Used for | Read | Write | Execute | Network |
|---|---|---|---|---|---|
| Claude Code (Opus 5.5, desktop app, auto permission mode) + subagents (Sonnet 5.5) | Most of the M2 backend, tests, CI, docs; scripted subagents for mail-mcp and the Q-LLM worker | The repo, the course PDFs one folder up | The repo working tree only; commits on `main` under the reviewing member's identity | Local shell (Git Bash/PowerShell), Docker, uv/pip within the repo's venvs | Package registries (PyPI, npm, PyTorch CPU index), Hugging Face (pinned model fetch), GitHub (`git ls-remote` to verify action SHAs), the model provider (Gemini, then OpenAI, DV-12 and DV-19) only through `backend/app/llm/` |
| Claude (claude.ai, Opus 5.5), used by Kirollos | CI syntax fix, README Windows steps, R1 to R11 evidence map, provider switch configuration, report revisions | The repo folder through the desktop connection | The repo working tree and the `.env` model settings, never the key | A Linux shell with the repo folder only; no Docker, no push | Package registries, provider pricing and data-policy pages |
| Cursor / Copilot (team members, ad hoc) | Small edits, UI | Open files | Open files | No | Vendor completions only |

What the assistants could **not** do by configuration and practice: push to the remote, publish packages or images,
read `.env` values into prompts on purpose (secrets live only in the git-ignored `.env`), approve their own permission
prompts, or run commands against systems other than ours (`.cursorrules` rule 10). One destructive command an assistant
proposed (`taskkill /IM python.exe`, killing every Python process) was blocked by the permission classifier and replaced
with a scoped background task.

**Secrets handed to an assistant (T-23).** Provider API keys were pasted into assistant chats so the assistant could
write `.env`: the Gemini key during the build and the OpenAI key on 2026-12-09. Each was written only to the git-ignored
`.env` (checked with `git check-ignore`) and never printed in tool output, but it stays in the chat history. Treatment:
rotate the key. The Gemini key was rotated on 2026-12-07. Policy since: a person types keys into `.env`; keys are never
pasted into an assistant chat.

## Rules files given to the assistants

- `.cursorrules` (also referenced from `CLAUDE.md`): secrets, the 3-point admission rule, pin everything, no pickle /
  `trust_remote_code`, no tool taking `student_id`/recipient/SQL, no approval tool, bound SQL parameters only, sanitizer
  only, all provider calls through `llm/`, no raw syllabus text to the provider, no outbound probing.
- `IMPLEMENTATION.md` §2 invariants and §13 "Do not".
- Changing `.cursorrules` needs a reviewed PR (it is code: a poisoned rules file is a supply-chain attack on every
  assistant session). Changes so far: rule 8/9 reworded from "OpenAI" to "the model provider" for DV-12.

## Review gate for AI-authored changes

1. Every AI-authored change is reviewed by a human team member before merge (module owner where possible); the PR template
   asks which assistant was used and what it touched.
2. Commit messages name the control and threat IDs; `docs/progress.md` gets one line per change.
3. CI gates run on every push/PR: unit + worker + mail-mcp tests, DB smoke, the control verification suite, pin gate, pip-audit,
   npm audit, gitleaks, Trivy, SBOM/AI-BOM + licence gate, ModelScan. A red gate blocks the merge, whoever wrote the code.
4. **Dependency admission:** any package an assistant suggests is checked (exists, exact name, credible maintainer) and
   recorded in `docs/admission-log.md` with "Suggested by AI? Yes". Applied this milestone to PyJWT, torch (CPU), modelscan.
5. **Pins an assistant writes are verified, not trusted.** Example caught in this milestone: an assistant wrote a GitHub
   Action commit SHA from memory for `actions/upload-artifact@v4.6.2`; it was checked with `git ls-remote`, found wrong,
   and corrected before commit (`67a67ba`). Model hashes are only ever taken from the hub's LFS metadata and re-verified at load.
6. Subagent output is treated like a contributor's PR: its report is read, its tests re-run by the main session, and the
   cross-component contract checked (e.g. the backend and mail-mcp agree byte-for-byte on a shared capability test vector).

## Residual risk

A reviewer can miss a subtle flaw in a large AI-written change. Mitigations: small commits per control, the verification
suite exercises each control against canaries on a real database, and the deterministic controls (SQL rules, RLS,
capability tokens) mean a flaw in agent-side code is not enough to break a security objective on its own.
