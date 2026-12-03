"""C-03 / T-05: the model lock refuses tampered, missing, unlisted and pickle files (VT-05 basis)."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("model_lock", ROOT / "scripts/model_lock.py")
ml = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ml)


def _entry(tmp: Path, files: dict[str, bytes]) -> dict:
    for name, data in files.items():
        (tmp / name).write_bytes(data)
    return {"repo": "test/model", "commit": "0" * 40,
            "files": [{"path": n, "sha256": hashlib.sha256(d).hexdigest(), "size": len(d)} for n, d in files.items()]}


def test_real_lock_pins_commits_and_safetensors_only():
    lock = ml.load_lock()
    assert {m["role"] for m in lock["models"]} == {"qllm", "embedding"}
    for m in lock["models"]:
        assert len(m["commit"]) == 40
        assert m["format"] == "safetensors"
        assert any(f["path"] == "model.safetensors" for f in m["files"])
        assert not any(f["path"].endswith(ml.FORBIDDEN_SUFFIXES) for f in m["files"])
        assert all(len(f["sha256"]) == 64 for f in m["files"])


def test_matching_files_verify(tmp_path):
    e = _entry(tmp_path, {"model.safetensors": b"weights", "config.json": b"{}"})
    ml.verify_model_dir(e, tmp_path)


def test_tampered_shard_is_refused(tmp_path):
    """VT-05 canary: flip one byte of the weights."""
    e = _entry(tmp_path, {"model.safetensors": b"weights"})
    (tmp_path / "model.safetensors").write_bytes(b"weightz")
    with pytest.raises(ml.ModelIntegrityError):
        ml.verify_model_dir(e, tmp_path)


def test_unlisted_pickle_file_is_refused(tmp_path):
    e = _entry(tmp_path, {"model.safetensors": b"weights"})
    (tmp_path / "pytorch_model.bin").write_bytes(b"pickle")
    with pytest.raises(ml.ModelIntegrityError):
        ml.verify_model_dir(e, tmp_path)


def test_missing_file_is_refused(tmp_path):
    e = _entry(tmp_path, {"model.safetensors": b"weights", "config.json": b"{}"})
    (tmp_path / "config.json").unlink()
    with pytest.raises(ml.ModelIntegrityError):
        ml.verify_model_dir(e, tmp_path)
