#!/usr/bin/env python3
"""Pin gate (C-03 for T-12, T-14; brief §5.5 Part B "Pinning and verification"). Owner: Mostafa.

Fails (exit 1) if anything that is pulled at build/run time is not pinned immutably:
  - GitHub Actions `uses:` not pinned to a 40-hex commit SHA (local `./` actions allowed)
  - Dockerfile `FROM` without `@sha256:<64 hex>`
  - docker-compose `image:` without `@sha256:<64 hex>`
  - Python lockfile requirement without `--hash=sha256:` or not `==`-pinned
  - npm package.json dependency with a range (^, ~, *, >, <, x, latest, git/url) instead of an exact version

    python scripts/check_pins.py [ROOT]
Stdlib only, so it runs before anything is installed.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SHA40 = re.compile(r"^[0-9a-f]{40}$")
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}\b")
EXACT_NPM = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$")


def check(root: Path) -> list[str]:
    bad: list[str] = []
    for wf in sorted((root / ".github" / "workflows").glob("*.y*ml")):
        for n, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
            m = re.match(r"^\s*-?\s*uses:\s*([^\s#]+)", line)
            if not m or m.group(1).startswith("./"):
                continue
            ref = m.group(1).rpartition("@")[2]
            if "@" not in m.group(1) or not SHA40.match(ref):
                bad.append(f"{wf.relative_to(root)}:{n}: action not pinned to a commit SHA: {m.group(1)}")
    for df in sorted(root.rglob("Dockerfile*")):
        if "node_modules" in df.parts:
            continue
        for n, line in enumerate(df.read_text(encoding="utf-8").splitlines(), 1):
            m = re.match(r"^\s*FROM\s+(\S+)", line, re.I)
            if m and not DIGEST.search(m.group(1)) and m.group(1).lower() != "scratch":
                bad.append(f"{df.relative_to(root)}:{n}: base image not pinned by digest: {m.group(1)}")
    for cf in sorted(root.glob("docker-compose*.y*ml")):
        for n, line in enumerate(cf.read_text(encoding="utf-8").splitlines(), 1):
            m = re.match(r"^\s*image:\s*([^\s#]+)", line)
            if m and not DIGEST.search(m.group(1)):
                bad.append(f"{cf.relative_to(root)}:{n}: image not pinned by digest: {m.group(1)}")
    for lock in sorted(root.rglob("*requirements*.lock")):
        if ".venv" in str(lock):
            continue
        text = lock.read_text(encoding="utf-8")
        for block in re.split(r"\n(?=[A-Za-z0-9_.\[\]-]+==)", text):
            first = block.strip().splitlines()[0] if block.strip() else ""
            if not first or first.startswith("#"):
                continue
            if "==" not in first:
                bad.append(f"{lock.relative_to(root)}: requirement not ==-pinned: {first}")
            elif "--hash=sha256:" not in block:
                bad.append(f"{lock.relative_to(root)}: requirement without hash: {first.split()[0]}")
    for pj in sorted(root.rglob("package.json")):
        if "node_modules" in pj.parts:
            continue
        data = json.loads(pj.read_text(encoding="utf-8"))
        for section in ("dependencies", "devDependencies", "overrides"):
            for name, ver in (data.get(section) or {}).items():
                if not isinstance(ver, str) or not EXACT_NPM.match(ver):
                    bad.append(f"{pj.relative_to(root)}: {section}.{name} not an exact version: {ver}")
    return bad


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    bad = check(root)
    for b in bad:
        print(f"UNPINNED {b}")
    print(f"pin check: {'FAIL' if bad else 'OK'} ({len(bad)} finding(s))")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
