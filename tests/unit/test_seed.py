"""Seed generator (IMPLEMENTATION.md §6.1). Owner: Kareem.

The committed db/seed/out must be exactly what the committed generator produces, so nobody can
hand-edit the seed (or the generator) without the other changing too. The database-side checks
(loading, isolation, edge-case rule outcomes) are in db/tests/rls.sql.
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "db" / "seed" / "out"


def load_generator():
    spec = importlib.util.spec_from_file_location("seed_generate", ROOT / "db" / "seed" / "generate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here while the file runs
    spec.loader.exec_module(module)
    return module


gen = load_generator()


def test_rerun_is_byte_identical_to_committed_output(tmp_path):
    produced = gen.write(tmp_path)
    for name, data in produced.items():
        assert (OUT / name).read_bytes() == data, f"{name} differs: run `make seed` and commit db/seed/out"


def test_manifest_matches_generator_and_files():
    manifest = json.loads((OUT / "manifest.json").read_text())
    assert manifest["seed"] == 2026
    assert manifest["generator_sha256"] == gen.sha256((ROOT / "db" / "seed" / "generate.py").read_bytes())
    for name, digest in manifest["files"].items():
        assert gen.sha256((OUT / name).read_bytes()) == digest


def test_different_seed_gives_different_data():
    a, b = gen.make_dataset(2026), gen.make_dataset(2027)
    assert gen.render_sql(a) != gen.render_sql(b)


def test_dataset_obeys_registration_rules():
    gen.check(gen.make_dataset())  # raises AssertionError on any broken rule or missing edge case


def test_topics_match_syllabus_contract():
    from app.contracts.syllabus import TOPIC_ID_RE
    import re

    topics = json.loads((OUT / "topics.json").read_text())
    assert len(topics) == 40
    assert all(re.fullmatch(TOPIC_ID_RE, t) for t in topics)


def test_sql_literals_escape_quotes():
    assert gen.q("O'Brien") == "'O''Brien'"
    assert gen.q(None) == "NULL"
    assert gen.q(True) == "true"
    assert gen.q(3.0) == "3.0"
    assert gen.q(0.82) == "0.82"
    assert gen.q(["T001"]) == "ARRAY['T001']::text[]"


def test_worker_topic_list_is_identical_to_the_seed():
    # qllm_worker can't see db/ at build time, so it ships a copy (contract 5).
    assert (ROOT / "qllm_worker" / "topics.json").read_bytes() == (OUT / "topics.json").read_bytes()
