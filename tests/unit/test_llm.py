"""llm/ wrapper: modes, fail-closed budget, replay, provider wire format (C-02, C-14; T-08)."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

import app.llm as llm
from app.contracts.tools import openai_tool_schemas
from app.limits.ledger import BudgetExceeded, LedgerConfig, SpendLedger

from .fakedb import FakeDB

MSGS = [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]
TOOLS = openai_tool_schemas()


def cfg(mode, model="gemini-2.5-flash", key="test-key"):
    return llm.LlmConfig(mode=mode, provider="gemini", model=model, base_url="http://x", api_key=key)


class FakeClient:
    def __init__(self, raw=None, exc=None):
        self.raw, self.exc, self.sent = raw, exc, None
        self.chat = self
        self.completions = self

    def create(self, **kw):
        self.sent = kw
        if self.exc:
            raise self.exc
        return self.raw


RAW = {"model": "gemini-2.5-flash", "choices": [{"message": {"role": "assistant", "content": None,
       "tool_calls": [{"id": "c1", "type": "function",
                       "function": {"name": "check_section", "arguments": "{\"section_id\":\"CSCE-3401-01\"}"}}]}}],
       "usage": {"prompt_tokens": 1200, "completion_tokens": 40}}


def ledger(db):
    return SpendLedger(connect=db, config=LedgerConfig("dev", Decimal("10")))


def test_stub_default_and_script():
    m = llm.Llm(cfg("stub"), ledger=ledger(FakeDB(fail=True)))
    assert "stub" in m.complete(MSGS, TOOLS, user_id="2026014", session=None).content
    llm.set_stub_script(lambda msgs, tools: RAW)
    try:
        r = m.complete(MSGS, TOOLS, user_id="2026014", session=None)
        assert r.tool_calls[0].name == "check_section" and r.prompt_tokens == 1200
    finally:
        llm.set_stub_script(None)


def test_live_authorizes_calls_and_records(monkeypatch):
    db = FakeDB([[(Decimal("0"), 0, 0)], None])
    client = FakeClient(RAW)
    m = llm.Llm(cfg("live"), ledger=ledger(db), client_factory=lambda c: client)
    r = m.complete(MSGS, TOOLS, user_id="2026014", session=None)
    assert r.tool_calls[0].arguments == '{"section_id":"CSCE-3401-01"}'
    assert client.sent["temperature"] == 0 and client.sent["max_tokens"] == 1024
    assert all("strict" not in t["function"] for t in client.sent["tools"])   # gemini wire format
    assert [c[1].split()[0] for c in db.calls] == ["SELECT", "INSERT"]          # authorize, then record


def test_live_openai_uses_max_completion_tokens_and_keeps_strict():
    db = FakeDB([[(Decimal("0"), 0, 0)], None])
    client = FakeClient(RAW)
    c = llm.LlmConfig(mode="live", provider="openai", model="gpt-4o-mini-2024-07-18", base_url="http://x", api_key="test-key")
    m = llm.Llm(c, ledger=ledger(db), client_factory=lambda _: client)
    m.complete(MSGS, TOOLS, user_id="2026014", session=None)
    assert client.sent["max_completion_tokens"] == 1024 and "max_tokens" not in client.sent
    assert client.sent["extra_body"] == {"reasoning_effort": "none"} and client.sent["temperature"] == 0
    assert client.sent["tools"] == TOOLS                                         # strict schemas sent as is


def test_openai_reasoning_effort_other_than_none_drops_temperature(monkeypatch):
    monkeypatch.setenv("LLM_REASONING_EFFORT", "low")
    assert llm._sampling_args("openai") == {"max_completion_tokens": 1024, "extra_body": {"reasoning_effort": "low"}}
    monkeypatch.setenv("LLM_REASONING_EFFORT", "max")
    with pytest.raises(llm.LlmUnavailable):
        llm._sampling_args("openai")
    assert llm._sampling_args("gemini") == {"max_tokens": 1024, "temperature": 0}


def test_live_refuses_before_calling_when_over_budget():
    client = FakeClient(RAW)
    m = llm.Llm(cfg("live"), ledger=ledger(FakeDB([[(Decimal("9.9999"), 0, 0)]])), client_factory=lambda c: client)
    with pytest.raises(BudgetExceeded):
        m.complete(MSGS, TOOLS, user_id="2026014", session=None)
    assert client.sent is None                                                  # provider never reached


def test_live_refuses_unpinned_model_and_unreadable_ledger():
    client = FakeClient(RAW)
    with pytest.raises(BudgetExceeded):
        llm.Llm(cfg("live", model="gemini-flash-latest"), ledger=ledger(FakeDB([[(0, 0, 0)]])),
                client_factory=lambda c: client).complete(MSGS, TOOLS, user_id="2026014", session=None)
    with pytest.raises(BudgetExceeded):
        llm.Llm(cfg("live"), ledger=ledger(FakeDB(fail=True)),
                client_factory=lambda c: client).complete(MSGS, TOOLS, user_id="2026014", session=None)
    assert client.sent is None


def test_provider_error_is_generic():
    m = llm.Llm(cfg("live"), ledger=ledger(FakeDB([[(0, 0, 0)]])),
                client_factory=lambda c: FakeClient(exc=RuntimeError("401 key AIza... invalid")))
    with pytest.raises(llm.LlmUnavailable) as e:
        m.complete(MSGS, TOOLS, user_id="2026014", session=None)
    assert "AIza" not in str(e.value)


def test_live_without_key_fails_closed():
    m = llm.Llm(cfg("live", key=""), ledger=ledger(FakeDB([[(0, 0, 0)]])))
    with pytest.raises(llm.LlmUnavailable):
        m.complete(MSGS, TOOLS, user_id="2026014", session=None)


def test_replay_hit_and_miss(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "REPLAY_DIR", tmp_path)
    m = llm.Llm(cfg("replay"), ledger=ledger(FakeDB(fail=True)))
    with pytest.raises(llm.LlmUnavailable):
        m.complete(MSGS, TOOLS, user_id="2026014", session=None)
    (tmp_path / f"{llm.request_key('gemini-2.5-flash', MSGS, TOOLS)}.json").write_text(json.dumps(RAW))
    assert m.complete(MSGS, TOOLS, user_id="2026014", session=None).tool_calls[0].name == "check_section"


def test_aliased_model_is_logged_and_charged_at_the_pin(caplog):
    """DV-18: the provider answered a pinned ID with a newer model. The call works, but the operator sees it."""
    db = FakeDB([[(Decimal("0"), 0, 0)], None])
    raw = dict(RAW, model="models/gemini-3.6-flash")
    m = llm.Llm(cfg("live"), ledger=ledger(db), client_factory=lambda c: FakeClient(raw))
    with caplog.at_level("WARNING", logger="uniguide.llm"):
        m.complete(MSGS, TOOLS, user_id="2026014", session=None)
    assert "served model gemini-3.6-flash for pinned gemini-2.5-flash" in caplog.text
    assert db.calls[-1][2][1] == "gemini-2.5-flash"          # ledger row uses the pinned model's price


def test_same_model_is_not_logged(caplog):
    db = FakeDB([[(Decimal("0"), 0, 0)], None])
    m = llm.Llm(cfg("live"), ledger=ledger(db), client_factory=lambda c: FakeClient(dict(RAW, model="models/gemini-2.5-flash")))
    with caplog.at_level("WARNING", logger="uniguide.llm"):
        m.complete(MSGS, TOOLS, user_id="2026014", session=None)
    assert "served model" not in caplog.text
