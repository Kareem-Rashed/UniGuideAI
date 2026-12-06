"""CMS two-admin approval (C-15, T-21) and advisor decisions (C-07, R10)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.advisor import service as advisor
from app.cms import service as cms

from .fakedb import FakeDB

CAT = {"courses": [{"course_code": "CSCE-4990", "title": "Capstone", "credits": 3, "prerequisites": ["CSCE-3401"]}],
       "sections": [{"section_id": "CSCE-4990-01", "course_code": "CSCE-4990", "capacity": 20}]}


@pytest.mark.parametrize("bad", [
    {"courses": [{**CAT["courses"][0], "credits": 9}], "sections": []},
    {"courses": CAT["courses"], "sections": [{"section_id": "MATH-1001-01", "course_code": "CSCE-4990", "capacity": 5}]},
    {"courses": [{**CAT["courses"][0], "prerequisites": ["CSCE-4990"]}], "sections": []},
    {"courses": CAT["courses"] * 2, "sections": []},
    {"courses": [{**CAT["courses"][0], "title": "<script>"*100}], "sections": []},
    {"courses": CAT["courses"], "sections": [], "restricted": True},
])
def test_catalog_schema_rejects(bad):
    with pytest.raises(cms.CatalogError):
        cms.validate(bad)


def test_proposer_cannot_approve_own_request():
    now = datetime.now(timezone.utc)
    audit = []
    db = FakeDB([[(1, "ADM001", None, "pending", CAT, now)]])
    with pytest.raises(cms.CatalogError) as e:
        cms.decide("ADM001", 1, "approve", connect=db, audit=audit.append, reindex=lambda: None)
    assert e.value.code.value == "E_DENIED" and audit[0].verdict == "denied:E_DENIED"
    assert not any(c[1].startswith("INSERT") for c in db.calls)


def test_second_admin_applies_in_one_transaction():
    now = datetime.now(timezone.utc)
    audit = []
    db = FakeDB([[(1, "ADM001", None, "pending", CAT, now)], 1, 0, 1, 1, 1, [(1, "ADM001", "ADM002", "applied", CAT, now)]])
    out = cms.decide("ADM002", 1, "approve", connect=db, audit=audit.append, reindex=lambda: None)
    assert out["status"] == "applied" and out["approved_by"] == "ADM002"
    assert len(db.roles) == 1 and db.roles[0][0] == "catalog_admin"         # one connection = one transaction
    assert audit[0].approver == "ADM002"


def test_advisor_decision_is_audited_before_and_after():
    audit = []
    code = advisor.decide("ADV001", 19, "approved", "ok", connect=FakeDB([[("OK",)]]), audit=audit.append)
    assert code == "OK" and [a.verdict for a in audit] == ["requested:approved", "approved"]
    assert all(a.phase == "human" and a.approver == "ADV001" for a in audit)
    assert advisor.decide("ADV001", 19, "maybe", None, connect=FakeDB(), audit=audit.append) == "E_INVALID"
