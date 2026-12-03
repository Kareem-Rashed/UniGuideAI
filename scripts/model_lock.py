#!/usr/bin/env python3
"""Fetch and verify pinned models against models/models.lock.yaml (C-03, T-05). Owner: Mostafa.

  python scripts/model_lock.py fetch  [--role qllm|embedding]   # download pinned files, verify
  python scripts/model_lock.py verify [--role ...]              # verify what is on disk

Services call verify_model_dir() at load time and refuse to start on any mismatch. Loading then
happens offline (HF_HUB_OFFLINE=1) with safetensors only and trust_remote_code=False.
Stdlib only, so it can run anywhere without adding a dependency.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "models" / "models.lock.yaml"
CACHE = Path(os.environ.get("MODEL_CACHE", ROOT / "models" / "cache"))
FORBIDDEN_SUFFIXES = (".bin", ".pt", ".pth", ".pkl", ".pickle", ".ckpt", ".h5", ".msgpack")


class ModelIntegrityError(Exception):
    pass


def load_lock(path: Path = LOCK) -> dict:
    text = "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("#"))
    return json.loads(text)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def model_dir(entry: dict, cache: Path = CACHE) -> Path:
    return cache / entry["repo"].replace("/", "__") / entry["commit"]


def verify_model_dir(entry: dict, directory: Path) -> None:
    """Raise ModelIntegrityError unless `directory` holds exactly the locked files with matching hashes."""
    expected = {f["path"]: f for f in entry["files"]}
    present = {str(p.relative_to(directory)) for p in directory.rglob("*") if p.is_file()}
    extra = present - set(expected)
    if extra:
        raise ModelIntegrityError(f"{entry['repo']}: unlisted files present: {sorted(extra)}")
    for name, f in expected.items():
        if name.endswith(FORBIDDEN_SUFFIXES):
            raise ModelIntegrityError(f"{entry['repo']}: lock lists a pickle-format file {name}")
        p = directory / name
        if not p.is_file():
            raise ModelIntegrityError(f"{entry['repo']}: missing {name}")
        if p.stat().st_size != f["size"] or _sha256(p) != f["sha256"]:
            raise ModelIntegrityError(f"{entry['repo']}: hash mismatch for {name}")


def fetch(entry: dict, cache: Path = CACHE) -> Path:
    d = model_dir(entry, cache)
    d.mkdir(parents=True, exist_ok=True)
    for f in entry["files"]:
        target = d / f["path"]
        if target.is_file() and target.stat().st_size == f["size"] and _sha256(target) == f["sha256"]:
            continue
        url = f"https://huggingface.co/{entry['repo']}/resolve/{entry['commit']}/{f['path']}"
        tmp = target.with_suffix(target.suffix + ".part")
        print(f"fetch {entry['repo']}@{entry['commit'][:8]} {f['path']}", file=sys.stderr)
        with urllib.request.urlopen(url, timeout=60) as r, tmp.open("wb") as out:  # noqa: S310 (pinned https URL)
            while block := r.read(1 << 20):
                out.write(block)
        if tmp.stat().st_size != f["size"] or _sha256(tmp) != f["sha256"]:
            tmp.unlink()
            raise ModelIntegrityError(f"{entry['repo']}: downloaded {f['path']} does not match the lock")
        tmp.replace(target)
    verify_model_dir(entry, d)
    return d


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["fetch", "verify"])
    ap.add_argument("--role", choices=["qllm", "embedding"])
    args = ap.parse_args()
    for entry in load_lock()["models"]:
        if args.role and entry["role"] != args.role:
            continue
        try:
            d = fetch(entry) if args.action == "fetch" else model_dir(entry)
            if args.action == "verify":
                verify_model_dir(entry, d)
        except ModelIntegrityError as e:
            print(f"FAIL {e}", file=sys.stderr)
            return 1
        print(f"ok   {entry['role']}: {entry['repo']}@{entry['commit']} ({len(entry['files'])} files verified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
