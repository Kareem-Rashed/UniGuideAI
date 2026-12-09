"""audit/, limits/, kill switch (C-05, C-02, C-14; T-08, T-09, T-18)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.audit import alerts, writer
from app.audit.verify import ChainRow, verify_rows
from app.contracts.audit import GENESIS_HASH, AuditEvent, row_hash
from app.dispatch import killswitch
from app.limits.ledger import BudgetExceeded, LedgerConfig, SpendLedger, price
from app.limits.ratelimit import RateLimiter

from .fakedb import FakeDB


def ev(verdict="allowed", user="2026014", phase="proposal", **kw):
    return AuditEvent(phase=phase, user_id=user, tool="register_section",
                      arguments={"section_id": "CSCE-3401-01"}, verdict=verdict, **kw)


# ------------------------------------------------------------------ audit writer

def test_writer_inserts_as_audit_append_without_chain_fields():
    db = FakeDB()
    writer.record(ev(agent_session=uuid.uuid4(), capability_id="j1"), connect=db)
    role, sql, params = db.calls[0]
    assert role == "audit_append" and sql.startswith("INSERT INTO audit_log")
    assert params[0] == "proposal" and params[6] == "allowed"
    assert "''" in sql                              # prev_hash/hash left to the DB trigger (DV-04)


def test_writer_fails_closed_when_db_is_down():
    with pytest.raises(writer.AuditUnavailable):
        writer.record(ev(), connect=FakeDB(fail=True))


def test_writer_caps_untrusted_arguments():
    db = FakeDB()
    big = AuditEvent(phase="proposal", user_id="2026014", tool="submit_petition",
                     arguments={"justification": "x" * 20_000}, verdict="allowed")
    writer.record(big, connect=db)
    stored = json.loads(db.calls[0][2][5])
    assert stored["_truncated"] is True and len(stored["_prefix"]) == writer.MAX_ARG_CHARS


# ------------------------------------------------------------------ burst alerts

def test_burst_alert_per_user_fires_once_per_window():
    d = alerts.BurstDetector(per_user=3, global_=100, window=60)
    t = 1000.0
    assert d.observe(ev("denied:E_TAINTED"), now=t) == []
    assert d.observe(ev("allowed"), now=t + 1) == []                  # allowed calls don't count
    assert d.observe(ev("denied:E_UNKNOWN_TOOL"), now=t + 2) == []
    fired = d.observe(ev("E_TOKEN", phase="result"), now=t + 3)
    assert [a.kind for a in fired] == ["burst_user"] and fired[0].user_id == "2026014"
    assert d.observe(ev("denied:E_TAINTED"), now=t + 4) == []         # no repeat inside the window
    assert d.observe(ev("denied:E_TAINTED", user="2026002"), now=t + 5) == []


def test_burst_alert_global():
    d = alerts.BurstDetector(per_user=100, global_=4, window=60)
    fired = []
    for i in range(4):
        fired += d.observe(ev("denied:E_DENIED", user=f"20260{10 + i}"), now=500.0 + i)
    assert [a.kind for a in fired] == ["burst_global"]


def test_old_events_leave_the_window():
    d = alerts.BurstDetector(per_user=2, global_=100, window=60)
    d.observe(ev("denied:E_TAINTED"), now=0)
    assert d.observe(ev("denied:E_TAINTED"), now=61) == []


# ------------------------------------------------------------------ chain verifier (T-09)

def build_chain(n=4):
    rows, prev = [], GENESIS_HASH
    t0 = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
    for i in range(1, n + 1):
        f = dict(id=i, ts=t0 + timedelta(seconds=i), phase="proposal" if i % 2 else "result",
                 user_id="2026014", agent_session=None, capability_id=f"jti-{i}", tool="register_section",
                 arguments_text='{"section_id": "CSCE-3401-01"}', verdict="allowed" if i % 2 else "OK",
                 approver=None, prev_hash=prev)
        h = row_hash(**f)
        rows.append(ChainRow(**f, hash=h))
        prev = h
    return rows


def test_intact_chain_verifies():
    r = verify_rows(build_chain())
    assert r.ok and r.rows == 4


def test_edited_row_is_detected():
    rows = build_chain()
    rows[2] = ChainRow(**{**rows[2].__dict__, "verdict": "denied:E_PREREQ"})
    r = verify_rows(rows)
    assert not r.ok and r.first_bad_id == 3 and "content" in r.reason


def test_deleted_row_is_detected():
    rows = build_chain()
    del rows[1]
    r = verify_rows(rows)
    assert not r.ok and r.first_bad_id == 3 and "prev_hash" in r.reason


# ------------------------------------------------------------------ kill switch (invariant 10)

@pytest.mark.parametrize("db,expected", [
    (FakeDB([[(False,)]]), False),
    (FakeDB([[(True,)]]), True),
    (FakeDB([[]]), True),                  # row missing -> ON
    (FakeDB([[(None,)]]), True),           # not a boolean -> ON
    (FakeDB(fail=True), True),             # unreadable -> ON
])
def test_kill_switch_fails_closed(db, expected):
    assert killswitch.is_on(connect=db) is expected


def test_kill_switch_reads_as_dispatch_role():
    db = FakeDB([[(False,)]])
    killswitch.assert_off(connect=db)
    assert db.roles[0][0] == "dispatch_rw"
    with pytest.raises(killswitch.KillSwitchOn):
        killswitch.assert_off(connect=FakeDB(fail=True))


def test_kill_switch_toggle_is_audited_first():
    audited = []
    now = datetime.now(timezone.utc)
    db = FakeDB([1, [(True, "ADM001", now)]])
    out = killswitch.set_state(True, admin_id="ADM001", connect=db, audit=audited.append)
    assert audited[0].phase == "admin" and audited[0].user_id == "ADM001" and audited[0].arguments == {"on": True}
    assert out["on"] is True and db.roles[0][0] == "flag_admin"

    def broken_audit(_):
        raise writer.AuditUnavailable()
    db2 = FakeDB([1])
    with pytest.raises(writer.AuditUnavailable):
        killswitch.set_state(True, admin_id="ADM001", connect=db2, audit=broken_audit)
    assert db2.calls == []                  # no audit row -> flag not touched


# ------------------------------------------------------------------ rate limit (C-02)

def test_rate_limit_15_per_minute_per_subject():
    rl = RateLimiter()
    assert all(rl.allow("2026014", now=float(i)) for i in range(15))
    assert not rl.allow("2026014", now=15.0)
    assert rl.allow("2026002", now=15.0)
    assert rl.allow("2026014", now=60.5)


# ------------------------------------------------------------------ spend ledger (T-08)

CFG = LedgerConfig("dev", Decimal("5.00"))
SESSION = str(uuid.uuid4())


def authorize(db, cfg=CFG, est=3000, max_tokens=1024, model="gpt-4o-mini-2024-07-18"):
    SpendLedger(connect=db, config=cfg).authorize(model=model, user_id="2026014", session=SESSION,
                                                  est_prompt_tokens=est, max_tokens=max_tokens)


def test_price_of_a_typical_turn():
    assert price("gpt-4o-mini-2024-07-18", 3000, 300) == Decimal("0.00063")


def test_ledger_allows_under_budget():
    authorize(FakeDB([[(Decimal("1.00"), 1000, 1000)]]))


@pytest.mark.parametrize("row,reason", [
    ((Decimal("4.9999"), 0, 0), "ceiling"),
    ((Decimal("0"), 199_000, 0), "student_daily"),
    ((Decimal("0"), 0, 99_000), "session"),   # just under SESSION_TOKENS = 100_000
])
def test_ledger_refuses_over_budget(row, reason):
    with pytest.raises(BudgetExceeded) as e:
        authorize(FakeDB([[row]]))
    assert e.value.reason == reason


@pytest.mark.parametrize("kwargs,reason", [
    (dict(db=FakeDB(fail=True)), "ledger_unreadable"),
    (dict(db=FakeDB(), cfg=LedgerConfig("dev", Decimal("0"))), "ceiling_zero"),
    (dict(db=FakeDB([[(0, 0, 0)]]), model="gpt-4o-2024-08-06"), "unpriced_model"),
])
def test_ledger_fails_closed(kwargs, reason):
    with pytest.raises(BudgetExceeded) as e:
        authorize(**kwargs)
    assert e.value.reason == reason


def test_ledger_record_appends_a_priced_row():
    db = FakeDB()
    cost = SpendLedger(connect=db, config=CFG).record(model="gpt-4o-mini-2024-07-18", user_id="2026014",
                                                      session=SESSION, prompt_tokens=2000, completion_tokens=100)
    assert cost == Decimal("0.00036")
    role, sql, params = db.calls[0]
    assert role == "spend_ledger" and sql.startswith("INSERT INTO llm_usage") and params[0] == "dev"
