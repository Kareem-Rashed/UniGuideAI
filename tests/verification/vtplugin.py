"""Collects control-verification results in the contract-9 format (brief §5.4). Owner: Mikhael.

Each VT test's docstring carries `threat:`, `canary:`, `controls:`, `expected:`, `kind:` lines; the
test reports what actually happened through the `observed` fixture. At the end of the session the
plugin writes docs/evidence/verification/<suite>.json, which scripts/vt_report.py merges into the
Markdown table used for traceability columns G-J. Loaded with `-p vtplugin` (no backend imports,
so the worker and mail-mcp suites can use it too).
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "evidence" / "verification"
FIELDS = ("threat", "canary", "controls", "expected", "kind")
_results: dict[str, dict] = {}


def _fields(doc: str | None) -> dict:
    out: dict[str, str] = {}
    key = None
    for raw in (doc or "").splitlines():
        line = raw.strip()
        head, sep, rest = line.partition(":")
        if sep and head in FIELDS:
            key = head
            out[key] = rest.split("  #")[0].strip()
        elif key and line:
            out[key] += " " + line
    return out


class _Observed:
    def __init__(self, nodeid: str) -> None:
        self.nodeid = nodeid
        self.lines: list[str] = []
        self.runs = 1
        self.passed_runs: int | None = None

    def __call__(self, text: str) -> None:
        self.lines.append(str(text))

    def fraction(self, passed: int, runs: int) -> None:
        self.runs, self.passed_runs = runs, passed


@pytest.fixture
def observed(request) -> _Observed:
    o = _Observed(request.node.nodeid)
    request.node._vt_observed = o
    return o


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.when != "call" and not (rep.when == "setup" and rep.outcome != "passed"):
        return
    f = _fields(getattr(item.function, "__doc__", None))
    if "threat" not in f:
        return
    o = getattr(item, "_vt_observed", None)
    vt = item.name.split("_")[1].upper() if item.name.startswith("test_vt") else item.name
    _results[item.nodeid] = {
        "vt": vt.replace("VT", "VT-"), "test": item.nodeid, **f,
        "observed": " | ".join(o.lines) if o else "",
        "runs": o.runs if o else 1,
        "passed_runs": (o.passed_runs if o and o.passed_runs is not None else (1 if rep.passed else 0)),
        "result": "pass" if rep.passed else ("skipped" if rep.skipped else "fail"),
    }


def pytest_sessionfinish(session, exitstatus):
    if not _results:
        return
    suite = os.environ.get("VT_SUITE", "backend")
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                                text=True, timeout=5).stdout.strip()
    except Exception:
        commit = ""
    doc = {"suite": suite, "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "commit": commit,
           "llm_mode": os.environ.get("LLM_MODE", "stub"), "python": platform.python_version(),
           "results": sorted(_results.values(), key=lambda r: (r["vt"], r["test"]))}
    (OUT / f"{suite}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
