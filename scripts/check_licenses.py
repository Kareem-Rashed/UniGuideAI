#!/usr/bin/env python3
"""Licence allow-list gate over CycloneDX SBOM/AI-BOM files (C-03 for T-19). Owner: Mostafa.

    python scripts/check_licenses.py docs/sbom/*.cdx.json

Checked: application dependencies (purl types pypi, npm, huggingface), ML models and datasets.
OS packages inside base images (purl deb/apk) are reported by the image scanner, not gated here.
A component fails if any licence it declares is neither on ALLOW nor recorded as an exception in
docs/sbom/licence-exceptions.json (component name + licence + justification + who agreed).
Components with no licence information are listed as UNKNOWN and fail too (fail closed) unless
excepted. Expressions are evaluated (OR: one allowed branch; AND: all terms; WITH: the base
licence). Exit 1 on any failure.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCEPTIONS = ROOT / "docs" / "sbom" / "licence-exceptions.json"
ALLOW = {
    "MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "Unlicense", "CC0-1.0",
    "PSF-2.0", "Python-2.0", "MPL-2.0", "Zlib", "BlueOak-1.0.0", "CC-BY-4.0", "BSD-3-Clause-Clear",
    "LicenseRef-UniGuide-Synthetic", "LicenseRef-UniGuide-Internal", "BSL-1.0", "CNRI-Python",
}
GATED_PURL = re.compile(r"^pkg:(pypi|npm|huggingface)/")
# Normalise the free-text names scanners emit to SPDX ids.
ALIASES = {
    "apache 2.0": "Apache-2.0", "apache-2": "Apache-2.0", "apache license 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0", "apache license, version 2.0": "Apache-2.0",
    "mit license": "MIT", "bsd license": "BSD-3-Clause", "bsd": "BSD-3-Clause", "new bsd": "BSD-3-Clause",
    "bsd-3-clause license": "BSD-3-Clause", "isc license": "ISC", "python software foundation license": "PSF-2.0",
    "psf": "PSF-2.0", "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0", "the unlicense": "Unlicense",
    "gnu affero gpl 3.0": "AGPL-3.0", "agpl-3.0-only": "AGPL-3.0",
}


def _norm(s: str) -> str:
    s = s.strip()
    return ALIASES.get(s.lower(), s)


def expressions(comp: dict) -> list[str]:
    """Each licence entry as an SPDX-like expression string (scanners often put expressions in `name`)."""
    out = []
    for entry in comp.get("licenses") or []:
        if "expression" in entry:
            out.append(entry["expression"])
        elif "license" in entry:
            lic = entry["license"]
            out.append(lic.get("id") or lic.get("name") or "")
    return [x.strip() for x in out if x and x.strip()]


def _split_top(expr: str, op: str) -> list[str]:
    parts, depth, cur, toks = [], 0, [], expr.split()
    for t in toks:
        depth += t.count("(") - t.count(")")
        if t == op and depth == 0:
            parts.append(" ".join(cur)); cur = []
        else:
            cur.append(t)
    parts.append(" ".join(cur))
    return [p.strip() for p in parts if p.strip()]


def satisfied(expr: str, ok) -> bool:
    """OR: one branch suffices. AND: every term must pass. `X WITH exception`: X decides."""
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    ors = _split_top(expr, "OR")
    if len(ors) > 1:
        return any(satisfied(e, ok) for e in ors)
    ands = _split_top(expr, "AND")
    if len(ands) > 1:
        return all(satisfied(e, ok) for e in ands)
    return ok(_norm(expr.split(" WITH ")[0]))


def gated(comp: dict) -> bool:
    return comp.get("type") in ("machine-learning-model", "data") or bool(GATED_PURL.match(comp.get("purl", "")))


def check(files: list[Path], exceptions: list[dict]) -> tuple[list[str], int]:
    exc = {(e["component"].lower(), e["licence"]) for e in exceptions}
    bad: list[str] = []
    seen = 0
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        for comp in doc.get("components") or []:
            if not gated(comp):
                continue
            seen += 1
            name = comp.get("name", "?")
            excepted = lambda lic, n=name.lower(): (n, lic) in exc or (n, "*") in exc   # noqa: E731
            ok = lambda lic: lic in ALLOW or excepted(lic)                              # noqa: E731
            exprs = expressions(comp)
            if not exprs:
                if not excepted("UNKNOWN"):
                    bad.append(f"{f.name}: {name} {comp.get('version', '')}: no licence information (UNKNOWN)")
                continue
            for e in exprs:
                if not satisfied(e, ok):
                    bad.append(f"{f.name}: {name} {comp.get('version', '')}: licence {e} not allow-listed")
    return bad, seen


def main(argv: list[str]) -> int:
    files = [Path(a) for a in argv[1:]] or sorted((ROOT / "docs" / "sbom").glob("*.cdx.json"))
    exceptions = json.loads(EXCEPTIONS.read_text(encoding="utf-8")) if EXCEPTIONS.exists() else []
    bad, seen = check(files, exceptions)
    for b in bad:
        print(f"LICENCE {b}")
    print(f"licence gate: {'FAIL' if bad else 'OK'} ({seen} gated components in {len(files)} file(s), {len(bad)} finding(s))")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
