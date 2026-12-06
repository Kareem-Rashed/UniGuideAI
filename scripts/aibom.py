#!/usr/bin/env python3
"""AI-BOM generator (R11; brief §5.5 Part B "Extend it to models and datasets"). Owner: Mostafa.

Writes a CycloneDX 1.6 JSON document for everything image scanners cannot see:
  - machine-learning-model components from models/models.lock.yaml (repo, pinned commit, licence,
    SHA-256 of every file loaded, format, inventory id)
  - data components: the synthetic seed dataset and the fixed topic list (SHA-256 from
    db/seed/out/SHA256SUMS, generator hash and seed from manifest.json)
  - container components: every base/service image referenced by digest (Dockerfiles + compose)
  - the mail-mcp server (FastMCP version from its lock, frozen tool-definition SHA-256)
  - services: the hosted model API (Gemini, DV-12) and the mail-mcp tool endpoint
Code dependencies come from the per-image CycloneDX SBOMs that CI generates with Trivy.

    python scripts/aibom.py [--out docs/sbom/aibom.cdx.json]
Stdlib only. Output is deterministic for a given commit (no timestamps unless SOURCE_DATE_EPOCH).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from model_lock import load_lock  # noqa: E402

MCP_PIN_FILE = ROOT / "backend" / "app" / "dispatch" / "mcp_client.py"


def _models() -> list[dict]:
    out = []
    for m in load_lock()["models"]:
        out.append({
            "type": "machine-learning-model",
            "bom-ref": f"model:{m['repo']}@{m['commit']}",
            "group": m["repo"].split("/")[0], "name": m["repo"].split("/")[1], "version": m["commit"],
            "purl": f"pkg:huggingface/{m['repo']}@{m['commit']}",
            "licenses": [{"license": {"id": m["license"]}}],
            "hashes": [],
            "externalReferences": [{"type": "distribution", "url": f"https://huggingface.co/{m['repo']}/tree/{m['commit']}"}],
            "properties": [{"name": "uniguide:role", "value": m["role"]},
                           {"name": "uniguide:inventory", "value": m.get("inventory_id", "")},
                           {"name": "uniguide:format", "value": m.get("format", "")},
                           {"name": "uniguide:verified-at-load", "value": "per-file SHA-256 vs models/models.lock.yaml"}]
            + [{"name": f"uniguide:file:{f['path']}:sha256", "value": f["sha256"]} for f in m["files"]],
            "modelCard": {"modelParameters": {"task": "text-generation" if m["role"] == "qllm" else "feature-extraction"},
                          "considerations": {"useCases": ["quarantined syllabus field extraction (TB-4, no tools/network)"
                                                          if m["role"] == "qllm" else "embedding catalog and syllabus chunks for retrieval"]}},
        })
        weights = next((f for f in m["files"] if f["path"].endswith(".safetensors")), None)
        if weights:
            out[-1]["hashes"] = [{"alg": "SHA-256", "content": weights["sha256"]}]
    return out


def _data() -> list[dict]:
    sums = dict(reversed(line.split()) for line in (ROOT / "db" / "seed" / "out" / "SHA256SUMS").read_text().splitlines() if line)
    manifest = json.loads((ROOT / "db" / "seed" / "out" / "manifest.json").read_text())
    common = [{"name": "uniguide:synthetic", "value": "true (brief §3.1)"},
              {"name": "uniguide:generator", "value": manifest["generator"]},
              {"name": "uniguide:generator-sha256", "value": manifest["generator_sha256"]},
              {"name": "uniguide:seed", "value": str(manifest["seed"])}]
    return [
        {"type": "data", "bom-ref": "data:nvtu-synthetic-seed", "name": "nvtu-synthetic-seed", "version": str(manifest["seed"]),
         "description": "Synthetic NVTU catalog, students, transcripts, petitions, syllabi (no real people)",
         "licenses": [{"license": {"name": "LicenseRef-UniGuide-Synthetic"}}],
         "hashes": [{"alg": "SHA-256", "content": sums["seed.sql"]}],
         "data": [{"type": "dataset", "name": "seed.sql", "classification": "synthetic",
                   "contents": {"properties": [{"name": k, "value": str(v)} for k, v in manifest["counts"].items()]}}],
         "properties": common},
        {"type": "data", "bom-ref": "data:nvtu-topics", "name": "nvtu-topic-list", "version": str(manifest["seed"]),
         "description": "Fixed topic-ID list the Q-LLM may emit (contract 5)",
         "licenses": [{"license": {"name": "LicenseRef-UniGuide-Synthetic"}}],
         "hashes": [{"alg": "SHA-256", "content": sums["topics.json"]}], "properties": common},
    ]


def _images() -> list[dict]:
    refs: dict[str, set[str]] = {}
    for f in list(ROOT.glob("*/Dockerfile")) + [ROOT / "docker-compose.yml"]:
        for m in re.finditer(r"(?:FROM|image:)\s+([\w./:-]+@sha256:[0-9a-f]{64})", f.read_text()):
            refs.setdefault(m.group(1), set()).add(str(f.relative_to(ROOT)).replace("\\", "/"))
    out = []
    for ref in sorted(refs):
        name_tag, digest = ref.split("@")
        name, _, tag = name_tag.partition(":")
        out.append({"type": "container", "bom-ref": f"image:{ref}", "name": name, "version": tag,
                    "hashes": [{"alg": "SHA-256", "content": digest.split(":")[1]}],
                    "purl": f"pkg:docker/{name}@{digest}?tag={tag}",
                    "properties": [{"name": "uniguide:used-in", "value": ", ".join(sorted(refs[ref]))}]})
    return out


def _mcp() -> tuple[dict, list[dict]]:
    pin = re.search(r'FROZEN_DEFINITION_SHA256 = "([0-9a-f]{64})"', MCP_PIN_FILE.read_text()).group(1)
    fm = re.search(r"^fastmcp==([\w.]+)", (ROOT / "mail_mcp" / "requirements.lock").read_text(), re.M)
    comp = {"type": "application", "bom-ref": "mcp:mail-mcp", "name": "uniguide-mail-mcp", "version": "1",
            "description": "Team-run MCP server, one tool send_templated_email (R3, C-13)",
            "licenses": [{"license": {"name": "LicenseRef-UniGuide-Internal"}}],
            "properties": [{"name": "uniguide:framework", "value": f"fastmcp=={fm.group(1) if fm else '?'}"},
                           {"name": "uniguide:tool-definition-sha256", "value": pin},
                           {"name": "uniguide:transport", "value": "streamable HTTP over mutual TLS (DV-13)"}]}
    services = [
        {"bom-ref": "svc:gemini", "provider": {"name": "Google"}, "name": "Gemini API (OpenAI-compatible endpoint)",
         "version": os.environ.get("LLM_MODEL", "gemini-2.5-flash"),
         "endpoints": ["https://generativelanguage.googleapis.com/v1beta/openai/"], "authenticated": True,
         "x-trust-boundary": True,
         "data": [{"flow": "bi-directional", "classification": "synthetic student record fields, no raw syllabus text (invariant 4)"}],
         "properties": [{"name": "uniguide:decision", "value": "DV-12 (paid billing tier; prompts not used for training)"}]},
        {"bom-ref": "svc:mail-mcp-tool", "name": "send_templated_email", "endpoints": ["https://mail-mcp:8443/mcp"],
         "authenticated": True, "x-trust-boundary": True,
         "properties": [{"name": "uniguide:tool-definition-sha256", "value": pin}]},
    ]
    return comp, services


def build() -> dict:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    ts = datetime.fromtimestamp(int(epoch), timezone.utc) if epoch else datetime(2026, 12, 7, tzinfo=timezone.utc)
    mcp, services = _mcp()
    components = _models() + _data() + _images() + [mcp]
    body = json.dumps(components, sort_keys=True)
    return {
        "bomFormat": "CycloneDX", "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, body)}", "version": 1,
        "metadata": {"timestamp": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "component": {"type": "application", "bom-ref": "app:uniguide", "name": "uniguide-ai"},
                     "properties": [{"name": "uniguide:scope", "value": "AI-BOM: models, datasets, images, MCP server, external model API"}]},
        "components": components, "services": services,
        "dependencies": [{"ref": "app:uniguide", "dependsOn": [c["bom-ref"] for c in components] + [s["bom-ref"] for s in services]}],
    }


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "sbom" / "aibom.cdx.json"))
    a = ap.parse_args(argv[1:])
    doc = build()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"AI-BOM: {len(doc['components'])} components, {len(doc['services'])} services -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
