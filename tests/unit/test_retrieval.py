"""Embedder, indexer and retrieve() (C-03 for T-05; C-04 for T-06, T-07; invariant 7). Owner: Kareem.

Tests marked `needs_model` use the real bge-small weights from models/cache (CI fetches them
with scripts/model_lock.py, hash-verified). The cross-student database checks run against
Postgres in db/tests/rls.sql and in the live check recorded in docs/progress.md.
"""
import shutil
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest

from app.contracts.retrieval import TOP_K
from app.indexer import embedder as emb
from app.indexer.indexer import catalog_text, index_syllabus, reindex_catalog, syllabus_text
from app.retrieval.retriever import PgRetriever

ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = ROOT / "models" / "cache" / "BAAI__bge-small-en-v1.5" / emb.lock_entry()["commit"]
needs_model = pytest.mark.skipif(not (MODEL_DIR / "model.safetensors").exists(),
                                 reason="bge weights not fetched (python scripts/model_lock.py fetch --role embedding)")


def test_backend_lock_copy_is_identical_to_the_model_lock():
    # The backend image can't see models/ at build time, so it ships a copy.
    assert (ROOT / "backend" / "app" / "models.lock.yaml").read_bytes() == (ROOT / "models" / "models.lock.yaml").read_bytes()


# --------------------------------------------------------------------------- embedder (real weights)
@pytest.fixture(scope="module")
def model():
    return emb.Embedder(MODEL_DIR)


@needs_model
def test_tokenizer_matches_reference_ids(model):
    # Same ids as the Hugging Face BertTokenizer for bge (checked in docs/evidence/bge-parity.txt).
    assert model.tok.encode("CSCE-4502 AI Security") == [101, 20116, 3401, 1011, 10332, 2475, 9932, 3036, 102]


@needs_model
def test_embeddings_match_reference_values(model):
    # Values from the numpy embedder, which matched transformers + PyTorch to 4e-7 (bge-parity.txt).
    doc = model.embed(["CSCE-4502 AI Security (3 credits)."])[0]
    query = model.embed(["Can I take AI Security?"], query=True)[0]
    assert np.allclose(doc[:6], [-0.02142, -0.05747, -0.027795, -0.031879, 0.040792, -0.024027], atol=2e-6)
    assert np.allclose(query[:6], [-0.018676, -0.040695, -0.015072, -0.005011, 0.021596, 0.002189], atol=2e-6)
    assert doc.shape == (384,) and abs(float(np.linalg.norm(doc)) - 1.0) < 1e-5


@needs_model
def test_embeddings_rank_by_meaning(model):
    q = model.embed(["Which course covers threat modeling and hash functions?"], query=True)[0]
    docs = model.embed(["SEC 201 covers hash functions, MACs and threat modeling.",
                        "Calculus I: limits, derivatives and integrals.", "Shakespeare's sonnets and poetry."])
    assert list(np.argsort(-(docs @ q))) == [0, 1, 2]


@needs_model
def test_batching_does_not_change_results(model):
    texts = ["short", "a much longer sentence about operating systems and memory management", "x"]
    together = model.embed(texts)
    alone = np.stack([model.embed([t])[0] for t in texts])
    assert np.allclose(together, alone, atol=1e-5)


@needs_model
@pytest.mark.parametrize("victim", ["vocab.txt", "config.json", "model.safetensors"])
def test_tampered_model_file_is_refused(tmp_path, victim):
    for f in emb.NEEDED:
        try:
            (tmp_path / f).symlink_to(MODEL_DIR / f)
        except OSError:                       # Windows without symlink privilege
            shutil.copyfile(MODEL_DIR / f, tmp_path / f)
    (tmp_path / victim).unlink()
    data = bytearray((MODEL_DIR / victim).read_bytes()) if victim != "model.safetensors" else bytearray(b"x" * 64)
    data[-1:] = b"!"
    (tmp_path / victim).write_bytes(bytes(data))
    with pytest.raises(emb.ModelIntegrityError):
        emb.Embedder(tmp_path)


def test_file_missing_from_lock_is_refused(tmp_path):
    entry = {"files": [{"path": "config.json", "sha256": "0" * 64}]}
    with pytest.raises(emb.ModelIntegrityError):
        emb.verify(entry, tmp_path, names=("pytorch_model.bin",))   # e.g. the excluded pickle (SF-07)


def test_safetensors_reader_checks_sizes(tmp_path):
    import json, struct
    header = json.dumps({"w": {"dtype": "F32", "shape": [2, 2], "data_offsets": [0, 12]}}).encode()
    (tmp_path / "bad.safetensors").write_bytes(struct.pack("<Q", len(header)) + header + b"\0" * 16)
    with pytest.raises(emb.ModelIntegrityError):
        emb.read_safetensors(tmp_path / "bad.safetensors")


# --------------------------------------------------------------------------- indexer (fake DB)
class FakeEmbedder:
    def __init__(self):
        self.calls = []

    def embed(self, texts, *, query=False):
        self.calls.append((list(texts), query))
        return np.ones((len(texts), 384), dtype=np.float32) / np.sqrt(384)


class FakeConn:
    def __init__(self, results, log):
        self.results, self.log = results, log

    def execute(self, sql, params=()):
        self.log.append((sql, params))
        self._last = next((rows for key, rows in self.results.items() if key in sql), [])
        return self

    def fetchall(self):
        return self._last

    def cursor(self):
        conn = self

        class Cur:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def executemany(self, sql, rows):
                conn.log.append((sql, list(rows)))
        return Cur()


def fake_connect(results, log, roles):
    @contextmanager
    def connect(role, *, student_id=None, advisor_id=None):
        roles.append((role, student_id))
        yield FakeConn(results, log)
    return connect


def inserted(log):
    return [row for sql, rows in log if sql.startswith("INSERT INTO chunks") for row in rows]


def test_catalog_chunks_are_source_catalog_with_no_owner():
    log, roles = [], []
    n = reindex_catalog(FakeEmbedder(), connect=fake_connect(
        {"FROM courses": [("CSCE-4502", "AI Security", 3, "Prerequisites: CSCE-3401.")]}, log, roles))
    assert n == 1 and roles == [("indexer", None)]
    (source, owner, ref, content, _vec), = inserted(log)
    assert (source, owner, ref) == ("catalog", None, "CSCE-4502")
    assert content.startswith("CSCE-4502 AI Security (3 credits).")


def test_syllabus_chunk_takes_source_and_owner_from_the_store_not_the_content():
    # T-07: whatever the uploaded document claimed to be, D1 rows only become 'syllabus' chunks
    # owned by the uploader. Content is rebuilt from validated fields + our own topic labels.
    log, roles = [], []
    index_syllabus("7", FakeEmbedder(), connect=fake_connect({
        "FROM topics": [("T001", "Cryptography basics"), ("T011", "Threat modeling")],
        "FROM syllabi": [("7", "2026002", "SEC 201", 3.0, ["T001", "T011"], 0.8)],
    }, log, roles))
    (source, owner, ref, content, _vec), = inserted(log)
    assert (source, owner, ref) == ("syllabus", "2026002", "7")
    assert content == ("Uploaded external syllabus SEC 201, 3 credit hours. "
                       "Topics covered: Cryptography basics; Threat modeling. Match confidence 0.80.")
    assert any("DELETE FROM chunks WHERE source = 'syllabus' AND ref_id" in sql for sql, _ in log)


def test_chunk_text_is_capped_to_the_db_limit():
    assert len(catalog_text("CSCE-1101", "T", 3, "x" * 5000)) == 2000
    assert len(syllabus_text("SEC 201", 3.0, ["label"] * 500, 0.5)) == 2000


# --------------------------------------------------------------------------- retrieve() (fake DB)
def test_retrieve_runs_as_retriever_with_the_filter_in_the_query():
    log, roles = [], []
    rows = [(1, "catalog", "CSCE-4502", "AI Security"), (9, "syllabus", "3", "Uploaded external syllabus")]
    r = PgRetriever(FakeEmbedder(), connect=fake_connect({"FROM chunks": rows}, log, roles))
    chunks = r.retrieve("Can I take AI Security?", "2026014")
    assert roles == [("retriever", "2026014")]
    sql, params = log[-1]
    assert "source = 'catalog' OR owner_student_id = app.current_student()" in sql
    assert "LIMIT %s" in sql and params[1] == TOP_K
    assert [c.source for c in chunks] == ["catalog", "syllabus"]


def test_query_is_embedded_as_a_query_and_capped():
    fake = FakeEmbedder()
    PgRetriever(fake, connect=fake_connect({"FROM chunks": []}, [], [])).retrieve("q" * 9000, "2026014")
    (texts, is_query), = fake.calls
    assert is_query and len(texts[0]) == 2000


def test_empty_query_touches_nothing():
    roles = []
    assert PgRetriever(FakeEmbedder(), connect=fake_connect({}, [], roles)).retrieve("   ", "2026014") == []
    assert roles == []
