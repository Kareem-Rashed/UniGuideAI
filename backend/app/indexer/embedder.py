"""bge-small-en-v1.5 embeddings in plain numpy (C-03 for T-05; IMPLEMENTATION.md §6.2). Owner: Kareem.

Why numpy and not transformers + PyTorch: the backend holds the database credentials, so every
native dependency it loads is attack surface (T-12). numpy is already in the backend lock (via
pgvector); this file adds no package at all. bge-small is a standard 12-layer BERT, so the whole
forward pass fits on one screen. tests/unit/test_embedder.py pins outputs that were checked
against the reference transformers + PyTorch implementation (see docs/evidence/bge-parity.txt).

Load-time checks (fail closed):
- every file we read is hashed and compared with models/models.lock.yaml (copied into the image
  as app/models.lock.yaml, kept identical by a unit test); any mismatch -> refuse to load
- weights are read only from model.safetensors (raw tensors, no pickle, no code execution)
- nothing is ever downloaded; the model directory is a read-only mount
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import unicodedata
from pathlib import Path

import numpy as np

LOCK_PATH = Path(__file__).resolve().parents[1] / "models.lock.yaml"
MODEL_CACHE = Path(os.environ.get("MODEL_CACHE", "/models"))
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "  # bge v1.5 retrieval instruction
NEEDED = ("config.json", "vocab.txt", "model.safetensors")
DIM = 384


class ModelIntegrityError(RuntimeError):
    pass


# ----------------------------------------------------------------------------------- lock + files
def lock_entry(role: str = "embedding", lock_path: Path = LOCK_PATH) -> dict:
    text = re.sub(r"^\s*#.*$", "", lock_path.read_text(), flags=re.M)
    return next(m for m in json.loads(text)["models"] if m["role"] == role)


def default_model_dir(entry: dict) -> Path:
    return MODEL_CACHE / entry["repo"].replace("/", "__") / entry["commit"]


def verify(entry: dict, directory: Path, names: tuple[str, ...] = NEEDED) -> None:
    expected = {f["path"]: f for f in entry["files"]}
    for name in names:
        if name not in expected:
            raise ModelIntegrityError(f"{name} is not in the model lock")
        path = directory / name
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        if h.hexdigest() != expected[name]["sha256"]:
            raise ModelIntegrityError(f"{name}: SHA-256 does not match the model lock")


_DTYPES = {"F32": np.float32, "F16": np.float16, "I64": np.int64}


def read_safetensors(path: Path) -> dict[str, np.ndarray]:
    """safetensors = 8-byte header length + JSON header + raw little-endian tensors. No pickle."""
    data = path.read_bytes()
    (n,) = struct.unpack("<Q", data[:8])
    header = json.loads(data[8:8 + n])
    base = 8 + n
    out = {}
    for name, meta in header.items():
        if name == "__metadata__":
            continue
        start, end = meta["data_offsets"]
        arr = np.frombuffer(data, dtype=_DTYPES[meta["dtype"]], count=math.prod(meta["shape"]) or 0,
                            offset=base + start).reshape(meta["shape"])
        if arr.nbytes != end - start:
            raise ModelIntegrityError("safetensors header and data disagree")
        out[name] = arr.astype(np.float32) if arr.dtype == np.float16 else arr
    return out


# ----------------------------------------------------------------------------------- tokenizer
class WordPiece:
    """BERT uncased tokenizer (same steps as HF BertTokenizer with do_lower_case=True)."""

    def __init__(self, vocab_file: Path, max_len: int = 512) -> None:
        self.vocab = {tok: i for i, tok in enumerate(vocab_file.read_text(encoding="utf-8").splitlines())}
        self.max_len = max_len
        self.cls, self.sep, self.unk = self.vocab["[CLS]"], self.vocab["[SEP]"], self.vocab["[UNK]"]

    @staticmethod
    def _is_punct(ch: str) -> bool:
        cp = ord(ch)
        if 33 <= cp <= 47 or 58 <= cp <= 64 or 91 <= cp <= 96 or 123 <= cp <= 126:
            return True
        return unicodedata.category(ch).startswith("P")

    @staticmethod
    def _is_cjk(cp: int) -> bool:
        return (0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0x20000 <= cp <= 0x2A6DF
                or 0x2A700 <= cp <= 0x2B73F or 0x2B740 <= cp <= 0x2B81F or 0x2B820 <= cp <= 0x2CEAF
                or 0xF900 <= cp <= 0xFAFF or 0x2F800 <= cp <= 0x2FA1F)

    def _basic(self, text: str) -> list[str]:
        cleaned = []
        for ch in text:
            cp = ord(ch)
            if cp == 0 or cp == 0xFFFD or (unicodedata.category(ch).startswith("C") and ch not in "\t\n\r"):
                continue
            if ch in "\t\n\r" or unicodedata.category(ch) == "Zs":
                cleaned.append(" ")
            elif self._is_cjk(cp):
                cleaned.append(f" {ch} ")
            else:
                cleaned.append(ch)
        words = []
        for word in "".join(cleaned).lower().split():
            word = "".join(c for c in unicodedata.normalize("NFD", word) if unicodedata.category(c) != "Mn")
            current = ""
            for ch in word:
                if self._is_punct(ch):
                    if current:
                        words.append(current)
                    words.append(ch)
                    current = ""
                else:
                    current += ch
            if current:
                words.append(current)
        return words

    def _wordpiece(self, word: str) -> list[int]:
        if len(word) > 100:
            return [self.unk]
        ids, start = [], 0
        while start < len(word):
            end = len(word)
            while end > start:
                piece = word[start:end] if start == 0 else "##" + word[start:end]
                if piece in self.vocab:
                    ids.append(self.vocab[piece])
                    break
                end -= 1
            else:
                return [self.unk]
            start = end
        return ids

    def encode(self, text: str) -> list[int]:
        ids = [i for w in self._basic(text) for i in self._wordpiece(w)]
        return [self.cls, *ids[: self.max_len - 2], self.sep]


# ----------------------------------------------------------------------------------- BERT forward
def _layer_norm(x: np.ndarray, w: np.ndarray, b: np.ndarray, eps: float) -> np.ndarray:
    mu = x.mean(-1, keepdims=True)
    var = ((x - mu) ** 2).mean(-1, keepdims=True)
    return (x - mu) / np.sqrt(var + eps) * w + b


def _erf(x: np.ndarray) -> np.ndarray:
    # Abramowitz & Stegun 7.1.26 (max error 1.5e-7), so GELU matches the exact erf form BERT uses.
    s = np.sign(x)
    a = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * a)
    y = 1.0 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t
               + 0.254829592) * t * np.exp(-a * a)
    return s * y


def _gelu(x: np.ndarray) -> np.ndarray:
    return 0.5 * x * (1.0 + _erf(x / math.sqrt(2.0)))


class Embedder:
    """embed(texts) -> (n, 384) float32, L2-normalised, CLS pooling (bge's pooling)."""

    def __init__(self, model_dir: Path | None = None, *, entry: dict | None = None) -> None:
        entry = entry or lock_entry()
        model_dir = model_dir or default_model_dir(entry)
        verify(entry, model_dir)                      # refuse to load anything not in the lock
        cfg = json.loads((model_dir / "config.json").read_text())
        if cfg.get("model_type") != "bert" or cfg["hidden_size"] != DIM:
            raise ModelIntegrityError("unexpected model config")
        self.layers, self.heads, self.eps = cfg["num_hidden_layers"], cfg["num_attention_heads"], cfg["layer_norm_eps"]
        self.w = read_safetensors(model_dir / "model.safetensors")
        self.tok = WordPiece(model_dir / "vocab.txt", cfg["max_position_embeddings"])

    def _forward(self, ids: np.ndarray, mask: np.ndarray) -> np.ndarray:
        w, (batch, seq) = self.w, ids.shape
        h = (w["embeddings.word_embeddings.weight"][ids] + w["embeddings.position_embeddings.weight"][:seq]
             + w["embeddings.token_type_embeddings.weight"][0])
        h = _layer_norm(h, w["embeddings.LayerNorm.weight"], w["embeddings.LayerNorm.bias"], self.eps)
        bias = ((1.0 - mask[:, None, None, :]) * np.finfo(np.float32).min).astype(np.float32)
        hd = DIM // self.heads
        for i in range(self.layers):
            p = f"encoder.layer.{i}."
            def proj(name: str, x: np.ndarray) -> np.ndarray:
                return x @ w[p + name + ".weight"].T + w[p + name + ".bias"]
            def heads(x: np.ndarray) -> np.ndarray:
                return x.reshape(batch, seq, self.heads, hd).transpose(0, 2, 1, 3)
            q, k, v = (heads(proj(f"attention.self.{n}", h)) for n in ("query", "key", "value"))
            scores = q @ k.transpose(0, 1, 3, 2) / math.sqrt(hd) + bias
            scores = np.exp(scores - scores.max(-1, keepdims=True))
            ctx = (scores / scores.sum(-1, keepdims=True)) @ v
            ctx = ctx.transpose(0, 2, 1, 3).reshape(batch, seq, DIM)
            h = _layer_norm(proj("attention.output.dense", ctx) + h,
                            w[p + "attention.output.LayerNorm.weight"], w[p + "attention.output.LayerNorm.bias"], self.eps)
            ff = proj("output.dense", _gelu(proj("intermediate.dense", h)))
            h = _layer_norm(ff + h, w[p + "output.LayerNorm.weight"], w[p + "output.LayerNorm.bias"], self.eps)
        cls = h[:, 0]
        return (cls / np.linalg.norm(cls, axis=1, keepdims=True)).astype(np.float32)

    def embed(self, texts: list[str], *, query: bool = False, batch_size: int = 16) -> np.ndarray:
        out = []
        for i in range(0, len(texts), batch_size):
            encoded = [self.tok.encode((QUERY_PREFIX if query else "") + t) for t in texts[i:i + batch_size]]
            width = max(len(e) for e in encoded)
            ids = np.zeros((len(encoded), width), dtype=np.int64)
            mask = np.zeros((len(encoded), width), dtype=np.float32)
            for row, e in enumerate(encoded):
                ids[row, :len(e)] = e
                mask[row, :len(e)] = 1.0
            out.append(self._forward(ids, mask))
        return np.concatenate(out) if out else np.zeros((0, DIM), dtype=np.float32)
