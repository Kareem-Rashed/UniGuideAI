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
    audit, sent = [], []
    code = advisor.decide("ADV001", 19, "approved", "ok", connect=FakeDB([[("OK",)], [("2026014",)]]),
                          audit=audit.append, notify=lambda sid, pid, **_: sent.append((sid, pid)) or "OK")
    assert code == "OK" and [a.verdict for a in audit] == ["requested:approved", "approved", "OK"]
    assert all(a.phase == "human" and a.approver == "ADV001" for a in audit)
    assert advisor.decide("ADV001", 19, "maybe", None, connect=FakeDB(), audit=audit.append) == "E_INVALID"


def test_a_decision_emails_the_petition_owner_from_the_database():
    audit, sent = [], []
    db = FakeDB([[("OK",)], [("2026014",)]])
    advisor.decide("ADV001", 19, "rejected", None, connect=db, audit=audit.append,
                   notify=lambda sid, pid, **_: sent.append((sid, pid)) or "OK")
    assert sent == [("2026014", 19)]                       # owner read from petitions, not from the request
    assert db.roles == [("advisor_rw", {"advisor_id": "ADV001"})]
    assert audit[-1].tool == "send_notification" and audit[-1].arguments == {
        "template_id": "petition_decided", "reference_id": "P19"}


def test_a_refused_decision_sends_no_email():
    audit, sent = [], []
    code = advisor.decide("ADV001", 19, "approved", None, connect=FakeDB([[("E_NOT_FOUND",)]]), audit=audit.append,
                          notify=lambda *a, **_: sent.append(a) or "OK")
    assert code == "E_NOT_FOUND" and sent == [] and len(audit) == 2


def test_a_failed_email_does_not_undo_the_decision():
    audit = []
    code = advisor.decide("ADV001", 19, "approved", None, connect=FakeDB([[("OK",)], [("2026014",)]]),
                          audit=audit.append, notify=lambda *a, **_: "E_UPSTREAM")
    assert code == "OK" and audit[-1].verdict == "E_UPSTREAM"


def test_decision_email_mints_a_capability_bound_to_owner_and_petition(monkeypatch):
    seen = {}

    class Mail:
        def send(self, *, template_id, reference_id, capability):
            seen.update(template=template_id, ref=reference_id, cap=capability)
            return "OK"
    monkeypatch.setattr(advisor.killswitch, "assert_off", lambda **_: None)
    monkeypatch.setattr(advisor, "default_mail_client", lambda: Mail())
    minted = {}
    monkeypatch.setattr(advisor.mcp_cap, "mint", lambda **kw: (minted.update(kw) or "cap", None))
    assert advisor.email_decision("2026014", 19) == "OK"
    assert seen == {"template": "petition_decided", "ref": "P19", "cap": "cap"}
    assert minted["student_id"] == "2026014" and minted["reference_id"] == "P19"


def test_decision_email_respects_the_kill_switch(monkeypatch):
    def on(**_):
        raise advisor.killswitch.KillSwitchOn()
    monkeypatch.setattr(advisor.killswitch, "assert_off", on)
    monkeypatch.setattr(advisor, "default_mail_client", lambda: pytest.fail("mail must not be called"))
    assert advisor.email_decision("2026014", 19) == "E_KILL_SWITCH"
