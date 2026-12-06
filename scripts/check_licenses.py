#!/usr/bin/env python3
"""Licence allow-list gate over CycloneDX SBOM/AI-BOM files (C-03 for T-19). Owner: Mostafa.

    python scripts/check_licenses.py docs/sbom/*.cdx.json

Checked: application dependencies (purl types pypi, npm, huggingface), ML models and datasets.
OS packages inside base images (purl deb/apk) are reported by the image scanner, not gated here.
A component fails if any licence it declares is neither on ALLOW nor recorded as an exception in
docs/sbom/licence-exceptions.json (component name + licence + justification + who agreed).
Components with no licence information are listed as UNKNOWN and fail too (fail closed) unless
excepted. Exit 1 on any failure.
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
    "LicenseRef-UniGuide-Synthetic", "LicenseRef-UniGuide-Internal",
}
GATED_PURL = re.compile(r"^pkg:(pypi|npm|huggingface)/")
# Normalise the free-text names scanners emit to SPDX ids.
ALIASES = {
    "apache 2.0": "Apache-2.0", "apache-2": "Apache-2.0", "apache license 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0", "apache license, version 2.0": "Apache-2.0",
    "mit license": "MIT", "bsd license": "BSD-3-Clause", "bsd": "BSD-3-Clause", "new bsd": "BSD-3-Clause",
    "bsd-3-clause license": "BSD-3-Clause", "isc license": "ISC", "python software foundation license": "PSF-2.0",
    "psf": "PSF-2.0", "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0", "the unlicense": "Unlicense",
}


def _norm(s: str) -> str:
    s = s.strip()
    return ALIASES.get(s.lower(), s)


def licences(comp: dict) -> list[str]:
    out = []
    for entry in comp.get("licenses") or []:
        if "license" in entry:
            lic = entry["license"]
            out.append(_norm(lic.get("id") or lic.get("name") or ""))
        elif "expression" in entry:
            out += [_norm(x) for x in re.split(r"\s+(?:AND|OR|WITH)\s+|[()]", entry["expression"]) if x.strip()]
    return [x for x in out if x]


def gated(comp: dict) -> bool:
    return comp.get("type") in ("machine-learning-model", "data") or bool(GATED_PURL.match(comp.get("purl", "")))


def check(files: list[Path], exceptions: list[dict]) -> tuple[list[str], int]:
    exc = {(e["component"], e["licence"]) for e in exceptions}
    bad: list[str] = []
    seen = 0
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        for comp in doc.get("components") or []:
            if not gated(comp):
                continue
            seen += 1
            name = comp.get("name", "?")
            lics = licences(comp) or ["UNKNOWN"]
            for lic in lics:
                if lic in ALLOW or (name, lic) in exc or (name, "*") in exc:
                    continue
                # "A OR B": one allowed alternative is enough.
                if any(x in ALLOW for x in lics) and any(
                        "OR" in (e.get("expression") or "") for e in comp.get("licenses") or []):
                    continue
                bad.append(f"{f.name}: {name} {comp.get('version', '')}: licence {lic} not allow-listed")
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
