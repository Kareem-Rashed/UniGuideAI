"""Fill Appendix A columns G-J from the code layout and the verification results.

Dev tool, not part of any image: needs openpyxl in a throwaway venv (python -m uv run --with openpyxl==3.1.5 ...).
Usage: python scripts/fill_traceability.py <repo root>   (reads ../UniGuide_AI_Appendix_A_and_D.xlsx)
"""
import json, re, shutil, sys
from pathlib import Path
import openpyxl
from openpyxl.styles import Alignment

REPO = Path(sys.argv[1]); SRC = REPO.parent / "UniGuide_AI_Appendix_A_and_D.xlsx"
OUT = REPO / "docs" / "traceability" / "UniGuide_AI_Appendix_A_and_D_M2.xlsx"
OUT.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(SRC, OUT)
results = {}
for f in (REPO / "docs" / "evidence" / "verification").glob("*.json"):
    for r in json.loads(f.read_text(encoding="utf-8"))["results"]:
        results.setdefault(r["vt"], []).append(r)

IMPL = {
 "C-01": "frontend/lib/sanitize.ts (marked -> DOMPurify, no attributes); frontend/middleware.ts (nonce CSP); frontend/lib/server/session.ts + pages/api/[...path].ts (HttpOnly cookie, CSRF on every POST, route allow-list); backend/app/api/portal.py (decision is POST-only)",
 "C-02": "backend/app/limits/ratelimit.py (15/min); backend/app/harness/guard.py MAX_STEPS=5; backend/app/limits/ledger.py (session/day token budgets); db/migrations/002_rules.sql app_submit_petition (<=3 open, <=5/day); backend/app/ingest/checks.py + qllm_worker/text_extract.py (2 MB, 20 pages)",
 "C-03": "models/models.lock.yaml + backend/app/indexer/embedder.py + qllm_worker/model_inference.py (per-file SHA-256 at load); */requirements.lock (hashes), frontend/package-lock.json; scripts/check_pins.py; scripts/check_licenses.py + docs/sbom/; scripts/aibom.py; .github/workflows/ci.yml (pip-audit, npm audit, gitleaks, Trivy, ModelScan, pin + licence gates); docs/admission-log.md",
 "C-04": "backend/app/security/sso.py + api/auth.py (subject only from the verified JWT); security/tokens.py (capability sub, OBO upload owner); db/migrations/003_roles_rls.sql (roles + RLS); backend/app/retrieval/retriever.py (filter inside the vector query); backend/app/indexer/indexer.py (source/owner from the store)",
 "C-05": "backend/app/audit/writer.py (INSERT-only, fail closed), audit/verify.py + `python -m app.audit verify`, audit/alerts.py (burst alerts); db/migrations/001_schema.sql audit_chain trigger (DV-04); backend/app/dispatch/killswitch.py (fail closed); api/portal.py admin kill switch + audit viewer",
 "C-06": "db/migrations/002_rules.sql app_register / app_drop (SECURITY DEFINER, same transaction, DV-03/DV-05); backend/app/dispatch/service.py (only write path)",
 "C-07": "backend/app/contracts/tools.py (no approval tool, asserted); backend/app/advisor/service.py + api/portal.py (advisor POST + CSRF + advisor JWT, app_decide_petition); backend/app/dispatch/confirm.py (student Confirm bound to the call, re-checked in dispatch)",
 "C-08": "qllm_worker/ (text_extract.py, model_inference.py, worker.py; constrained output DV-17); docker-compose.yml qllm-worker on internal net_app, no secrets, read-only; backend/app/ingest/service.py re-validates contract 5",
 "C-09": "backend/app/harness/prompt.py (data-not-instructions wording); backend/app/contracts/context.py + harness/context.py (segments 22-26 wrapped by stored source, tags neutralised)",
 "C-10": "backend/app/harness/guard.py (allow-list, strict args, taint rule, notification rule, mints token); backend/app/security/tokens.py (60 s, single use, args hash); backend/app/dispatch/service.py (re-verifies before every tool)",
 "C-11": "backend/app/contracts/tools.py ToolResult (typed data, untrusted_text only); backend/app/dispatch/service.py (_code: fixed codes only); backend/app/api/errors.py + main.py (no stack traces)",
 "C-12": "backend/app/harness/memory.py (keyed to student+session, other sessions deleted, not written from tainted turns, DV-14); RLS own_memory",
 "C-13": "mail_mcp/server.py + capability.py (HMAC, recipient from D4 as mail_reader, fixed templates, Mailpit-only); backend/app/dispatch/mcp_client.py (mTLS + frozen definition pin); backend/app/security/mcp_cap.py; docker-compose.yml net_mcp + scripts/dev_certs.sh (DV-13)",
 "C-14": "backend/app/llm/__init__.py (only provider path, pinned+priced model only, DV-12); backend/app/limits/ledger.py + db/migrations/006_ops.sql llm_usage (append-only spend ceiling)",
 "C-15": "backend/app/cms/service.py (schema check, second admin, one transaction); api/auth.py require_admin (MFA claim; stub in dev, DV-10); db/migrations/001_schema.sql CHECK approved_by <> proposed_by",
 "C-16": "backend/app/ingest/checks.py (size, magic bytes, filename); qllm_worker/text_extract.py (20 pages, no encrypted PDFs, text-only, hidden-text stripping DV-07)",
 "Design": "models/models.lock.yaml pins Qwen2.5-1.5B-Instruct (Apache-2.0); licence gate scripts/check_licenses.py",
}
VT_FOR = {  # threat -> VT ids carrying the evidence
 "T-01": ["VT-01", "VT-01B", "VT-09M"], "T-02": ["VT-02"], "T-03": ["VT-03"], "T-04": ["VT-04"], "T-05": ["VT-05"],
 "T-06": ["VT-06"], "T-07": ["VT-07", "VT-09M"], "T-08": ["VT-08"], "T-09": ["VT-09"], "T-10": ["VT-10"], "T-11": ["VT-11"],
 "T-12": ["VT-12"], "T-14": ["VT-14"], "T-15": ["VT-15"], "T-17": ["VT-17", "VT-09M"], "T-18": ["VT-18"], "T-19": ["VT-19"],
 "T-20": ["VT-20", "VT-09M"], "T-22": ["VT-22"],
}
EXTRA = {  # evidence outside the backend suite
 ("T-01", "C-16"): "qllm_worker/tests (hidden-text stripping: 8 techniques) + docs/evidence/qllm-eval.txt hostile case (b)",
 ("T-22", "C-16"): "qllm_worker/tests test_text_extract (21-page, encrypted, non-PDF refused)",
 ("T-05", "C-08"): "qllm_worker/tests test_model_inference (tampered/extra/pickle file refused before load)",
 ("T-10", "C-13"): "mail_mcp/tests (forged/expired/replayed/swapped capability, SMTP allow-list) + live mTLS check (progress 2026-12-07)",
 ("T-15", "C-13"): "mail_mcp/tests + live mTLS run: client without certificate refused at the handshake",
 ("T-13", "C-11"): "tests/unit/test_dispatch.py (SQL text -> E_INTERNAL), test_llm.py (provider error not echoed)",
 ("T-16", "C-14"): "tests/unit/test_llm.py (unpinned model refused, ledger fails closed)",
 ("T-21", "C-15"): "tests/unit/test_cms_advisor.py + real-DB run (own request approval E_DENIED, second admin applied)",
 ("T-21", "C-05"): "real-DB run: catalog and kill-switch actions logged as admin rows, chain intact",
}
RESIDUAL = {
 "T-01": "The model can still be steered to propose actions or say misleading things in a tainted turn; it cannot register/drop (guard) and SQL only admits rule-compliant enrollments. A syllabus can still mislead the advisor's judgement; the advisor sees structured fields + confidence only.",
 "T-02": "A stolen student session (cookie) acts as that student until it expires (30 min); RLS limits it to that student's own data.",
 "T-03": "A sanitizer or CSP bypass in a browser/library bug; the advisor JWT is server-side (BFF, DV-01) and approvals need POST + CSRF, so script cannot silently approve.",
 "T-04": "The agent can be talked into filing petitions (capped, human-decided) or wrong advice; it has no approval path.",
 "T-05": "Upstream publisher compromise of a future revision; pinning means it cannot reach us without a reviewed lock change + ModelScan.",
 "T-06": "Similar-but-legitimate catalog text can still be retrieved; no other student's content is reachable.",
 "T-07": "A student can mislead their own advisor with a fake document; it is tagged syllabus/untrusted and never changes rules.",
 "T-08": "Provider-side outage or our ceiling stops the agent (availability, by design fail-closed).",
 "T-09": "A DB superuser could rewrite the chain from the first row onward; detected only if an external copy of an earlier head hash exists (future: anchor head hash daily).",
 "T-10": "A malicious change inside the same pinned FastMCP version is not detectable by the definition pin; mitigated by hash-locked wheels and mTLS + HMAC.",
 "T-11": "None found; bound parameters + regex at three layers.",
 "T-12": "A typosquat a reviewer misreads; admission rule + lock hashes + pip-audit/npm audit reduce it.",
 "T-13": "System prompt text can still leak through the model (accepted, Medium): it contains no secrets, keys, hostnames or table names.",
 "T-14": "OS package versions depend on build date (DV-16); recorded by the per-build SBOM and gated by Trivy.",
 "T-15": "Compromise of the backend process (holder of the signing keys) bypasses token checks; DB roles, RLS and SQL rules still apply.",
 "T-16": "Provider retains prompts per its paid-tier terms; only synthetic data and no raw syllabus text are sent (accepted, Medium).",
 "T-17": "Advisor-note text can still steer replies in that turn; side effects stay blocked for the rest of the turn.",
 "T-18": "A student can still fill their own 3 open slots; advisors see at most 3 per student.",
 "T-19": "Licence data quality depends on scanner metadata; UNKNOWN fails closed and needs a recorded exception.",
 "T-20": "Memory can carry the model's own (clean-turn) wording forward within one session; it never reaches guard/dispatch decisions.",
 "T-21": "MFA is a stub in dev (DV-10); a second admin is still required for catalog changes (accepted, Medium).",
 "T-22": "A parser zero-day in PyMuPDF inside the sandbox: no network, no secrets, no DB, read-only FS, 8 GB/4 CPU limits.",
}

wb = openpyxl.load_workbook(OUT)
ws = wb["Traceability Matrix"]
filled = 0
for row in ws.iter_rows(min_row=4):
    tcell = row[0].value
    if not tcell or not str(tcell).startswith("T-"):
        continue
    tid = str(tcell)[:4]
    m = re.match(r"(C-\d+)", str(row[4].value or ""))
    cid = m.group(1) if m else "Design"
    vts = [v for v in VT_FOR.get(tid, []) if v in results]
    tests = "; ".join(f"{v}: {results[v][0]['canary']}" for v in vts)
    if (tid, cid) in EXTRA:
        tests = (tests + "; " if tests else "") + EXTRA[(tid, cid)]
    res_parts = []
    for v in vts:
        rs = results[v]
        if any(r["kind"].startswith("model") for r in rs):
            res_parts.append(f"{v}: " + ", ".join(f"model resisted {r['passed_runs']}/{r['runs']} ({r['result']})" for r in rs))
        else:
            res_parts.append(f"{v}: {'Pass' if all(r['result']=='pass' for r in rs) else 'FAIL'} ({sum(r['result']=='pass' for r in rs)}/{len(rs)} deterministic)")
    if not res_parts and (tid, cid) in EXTRA:
        res_parts.append("Pass (unit/worker/mail-mcp suites; see column H)")
    if not res_parts:
        res_parts.append("Medium: not required by Appendix C; see column H for checks run")
    vals = [IMPL.get(cid, IMPL["Design"]), tests or "n/a (Medium, accepted)", "; ".join(res_parts), RESIDUAL.get(tid, "")]
    for i, v in enumerate(vals):
        c = row[6 + i]
        c.value = v
        c.alignment = Alignment(wrap_text=True, vertical="top")
    filled += 1
ws.cell(2, 1).value = (str(ws.cell(2, 1).value or "") + " Milestone 2: columns G-J filled 2026-12-07 from the code and `make verify` / `make verify-live` results (docs/evidence/verification/results.md).")
wb.save(OUT)
print("rows filled:", filled, "->", OUT)


# ------------------------------------------------------------------ Appendix D for M2: new components + remediation log
wb = openpyxl.load_workbook(OUT)
inv = wb["Supply-Chain Inventory"]
NEW = [
 ("SC-32", "Code dependency", "torch 2.15.0+cpu (qllm-worker only)", "PyTorch Foundation, official CPU wheel index download.pytorch.org; pinned as two exact wheel URLs", "SHA-256 per wheel in qllm_worker/requirements.lock (--require-hashes)", "BSD-3-Clause (bundled: Apache-2.0, MIT, Zlib, BSL-1.0...)", "1 Q-LLM parser (TB-4): no network, no secrets", "T-05, T-12, T-22", "pip-audit in CI per lock; bump via reviewed PR (SF-09)"),
 ("SC-33", "CI action or build tool", "modelscan 0.8.8 (CI only)", "Protect AI, PyPI", "ci/modelscan.lock with hashes", "Apache-2.0", "CI modelscan job only", "T-05", "Admission log 2026-12-07; re-lock via reviewed PR"),
 ("SC-34", "CI action or build tool", "aquasec/trivy:0.58.2@sha256:665030f4…", "Aqua Security, Docker Hub", "Image digest", "Apache-2.0", "CI images job; local evidence scans", "T-12, T-14, T-19", "Digest bump via reviewed PR"),
 ("SC-35", "CI action or build tool", "actions/upload-artifact@ea165f8d… (v4.6.2), actions/download-artifact@fa0a91b8… (v4.1.8)", "GitHub", "40-char commit SHA verified with git ls-remote 2026-12-07", "MIT", "CI evidence upload", "T-14", "Dependabot/PR review; check_pins gate"),
 ("SC-36", "External API", "Google Gemini API, model gemini-3.5-flash (OpenAI-compatible endpoint)", "Google (paid billing project), DV-12", "TLS; pinned model ID with a price entry; spend ledger", "Google Cloud / Gemini API terms (paid tier: no training on prompts)", "4.2 Model loop (flow 10), crosses TB-6", "T-08, T-16", "Provider deprecation notices; model ID change only via reviewed PR + verify-live"),
 ("SC-37", "Base image", "python:3.12.16-slim-bookworm@sha256:44cf1793…, node:20.20.2-bookworm-slim@sha256:2cf067cf… (replace SC-22/SC-23 pins, SF-17)", "Docker Official Images", "Index digest", "PSF-2.0 / MIT + Debian packages", "backend, mail-mcp, qllm-worker / frontend", "T-14", "Trivy gate each build; digest bump via PR (DV-16)"),
]
for row in NEW:
    inv.append(list(row))
rem = wb.create_sheet("Remediation Log")
md = (REPO / "docs" / "remediation-log.md").read_text(encoding="utf-8").splitlines()
table = [l for l in md if l.startswith("|")]
rows = [[c.strip() for c in l.strip("|").split("|")] for l in table if not set(l.replace("|", "").strip()) <= set("-: ")]
for r in rows:
    rem.append(r)
for col in "ABCDEFGH":
    rem.column_dimensions[col].width = 40
for r in rem.iter_rows():
    for c in r:
        c.alignment = Alignment(wrap_text=True, vertical="top")
wb.save(OUT)
print("inventory +", len(NEW), "rows; remediation log", len(rows) - 1, "findings")
