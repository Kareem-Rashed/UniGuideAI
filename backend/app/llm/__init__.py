"""Model-provider wrapper: the ONLY path to the hosted LLM (C-02, C-14; invariant 13; rule 8).

Owner: Kirollos + Mostafa. Provider: Google Gemini through its OpenAI-compatible endpoint, using the
already-pinned `openai` SDK (no new dependency); DV-12 records the switch from OpenAI.

LLM_MODE
  stub    deterministic: answers from a script registered by the test (or a fixed text reply)
  replay  answers from tests/fixtures/llm_replay/<sha256 of the request>.json; a miss is an error
  live    calls the provider. Every call: model must be priced (pinned allow-list) -> ledger
          authorize (fail closed) -> call -> ledger record. LLM_RECORD_DIR saves replay fixtures.

CI and unit tests never use live (IMPLEMENTATION.md §8). Prompts and completions are never logged.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..limits.ledger import PRICES_PER_MTOK, BudgetExceeded, SpendLedger

log = logging.getLogger("uniguide.llm")

DEFAULT_BASE_URL = {"gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
                    "openai": "https://api.openai.com/v1"}
TEMPERATURE = 0
MAX_TOKENS = 1024
TIMEOUT_SECONDS = 30
REPLAY_DIR = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "llm_replay"


class LlmUnavailable(Exception):
    """Provider error, replay miss, or bad configuration. Maps to E_UPSTREAM."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str          # raw JSON text from the model; validated by the guard, never trusted


@dataclass(frozen=True)
class LlmReply:
    content: str | None
    tool_calls: tuple[ToolCall, ...] = ()
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = ""


@dataclass(frozen=True)
class LlmConfig:
    mode: str
    provider: str
    model: str
    base_url: str
    api_key: str = field(repr=False, default="")

    @classmethod
    def from_env(cls) -> "LlmConfig":
        mode = os.environ.get("LLM_MODE", "stub")
        if mode not in ("live", "replay", "stub"):
            raise LlmUnavailable("bad LLM_MODE")
        provider = os.environ.get("LLM_PROVIDER", "gemini")
        if provider not in DEFAULT_BASE_URL:
            raise LlmUnavailable("bad LLM_PROVIDER")
        return cls(mode=mode, provider=provider,
                   model=os.environ.get("LLM_MODEL", "gemini-3.5-flash"),
                   base_url=os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL[provider]),
                   api_key=os.environ.get("LLM_API_KEY", ""))


def request_key(model: str, messages: list[dict], tools: list[dict]) -> str:
    blob = json.dumps({"model": model, "messages": messages, "tools": tools},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _estimate_tokens(messages: list[dict], tools: list[dict]) -> int:
    # Conservative: ~3 characters per token for mixed JSON/English.
    return len(json.dumps(messages)) // 3 + len(json.dumps(tools)) // 3 + 50


REASONING_EFFORTS = ("none", "low", "medium", "high", "default")   # default: send no reasoning_effort


def _sampling_args(provider: str) -> dict[str, Any]:
    """Output cap and sampling settings per provider (DV-19).

    OpenAI's newer models take the cap as max_completion_tokens (which also counts reasoning tokens, so
    the ledger's worst case still holds) and accept temperature only with reasoning_effort "none"; any
    other effort runs at the model's default sampling. Gemini's endpoint takes max_tokens and temperature.
    """
    if provider != "openai":
        return {"max_tokens": MAX_TOKENS, "temperature": TEMPERATURE}
    effort = os.environ.get("LLM_REASONING_EFFORT", "none")
    if effort not in REASONING_EFFORTS:
        raise LlmUnavailable("bad LLM_REASONING_EFFORT")
    # The pinned openai SDK (1.54.3, hash-locked) predates the reasoning_effort keyword, so it goes in the
    # request body as extra_body; upgrading the SDK would need the admission rule and a re-lock.
    args: dict[str, Any] = {"max_completion_tokens": MAX_TOKENS}
    if effort != "default":
        args["extra_body"] = {"reasoning_effort": effort}
    if effort == "none":
        args["temperature"] = TEMPERATURE
    return args


def _to_wire_tools(tools: list[dict], provider: str) -> list[dict]:
    if provider != "gemini":
        return tools
    # Gemini's OpenAI-compatible endpoint does not accept "strict"; the guard re-validates every
    # argument against the same schema anyway (C-10), so nothing depends on provider-side strictness.
    out = []
    for t in tools:
        fn = {k: v for k, v in t["function"].items() if k != "strict"}
        out.append({"type": "function", "function": fn})
    return out


def _parse(raw: dict[str, Any], model: str) -> LlmReply:
    msg = raw["choices"][0]["message"]
    calls = tuple(ToolCall(c.get("id") or f"call_{i}", c["function"]["name"], c["function"].get("arguments") or "{}")
                  for i, c in enumerate(msg.get("tool_calls") or []))
    usage = raw.get("usage") or {}
    return LlmReply(msg.get("content"), calls, int(usage.get("prompt_tokens") or 0),
                    int(usage.get("completion_tokens") or 0), raw.get("model") or model)


# ------------------------------------------------------------------ stub mode

StubScript = Callable[[list[dict], list[dict]], dict[str, Any]]
_stub_script: StubScript | None = None


def set_stub_script(script: StubScript | None) -> None:
    """Tests register a function (messages, tools) -> raw chat-completion dict."""
    global _stub_script
    _stub_script = script


def _stub(messages: list[dict], tools: list[dict], model: str) -> dict[str, Any]:
    if _stub_script is not None:
        return _stub_script(messages, tools)
    return {"model": model, "choices": [{"message": {"role": "assistant",
            "content": "UniGuide is running in stub mode; no model was called."}}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0}}


# ------------------------------------------------------------------ the one entry point

class Llm:
    def __init__(self, config: LlmConfig | None = None, ledger: SpendLedger | None = None,
                 client_factory: Callable[[LlmConfig], Any] | None = None) -> None:
        self.config = config or LlmConfig.from_env()
        self.ledger = ledger or SpendLedger()
        self._client_factory = client_factory
        self._client = None

    def _client_for_live(self):
        if self._client is None:
            if self._client_factory is not None:
                self._client = self._client_factory(self.config)
            else:
                if not self.config.api_key:
                    raise LlmUnavailable("LLM_API_KEY not set")
                from openai import OpenAI
                self._client = OpenAI(api_key=self.config.api_key, base_url=self.config.base_url,
                                      timeout=TIMEOUT_SECONDS, max_retries=1)
        return self._client

    def complete(self, messages: list[dict], tools: list[dict], *, user_id: str,
                 session: str | None) -> LlmReply:
        cfg = self.config
        if cfg.mode == "stub":
            return _parse(_stub(messages, tools, cfg.model), cfg.model)

        key = request_key(cfg.model, messages, tools)
        if cfg.mode == "replay":
            path = REPLAY_DIR / f"{key}.json"
            if not path.is_file():
                raise LlmUnavailable("replay miss")
            return _parse(json.loads(path.read_text(encoding="utf-8")), cfg.model)

        # live
        if cfg.model not in PRICES_PER_MTOK:
            raise BudgetExceeded("unpriced_model")          # only pinned, priced models may be called
        self.ledger.authorize(model=cfg.model, user_id=user_id, session=session,
                              est_prompt_tokens=_estimate_tokens(messages, tools), max_tokens=MAX_TOKENS)
        try:
            resp = self._client_for_live().chat.completions.create(
                model=cfg.model, messages=messages, tools=_to_wire_tools(tools, cfg.provider) or None,
                **_sampling_args(cfg.provider))
            raw = resp if isinstance(resp, dict) else resp.model_dump()
        except Exception as exc:                            # never echo provider errors to clients
            # Operator log only: the error class plus the provider's parameter name and code, which say
            # which setting was refused without logging any prompt or completion text.
            param, code = getattr(exc, "param", None), getattr(exc, "code", None)
            log.warning("provider call failed: %s param=%s code=%s", type(exc).__name__,
                        str(param)[:64] if param else "-", str(code)[:64] if code else "-")
            raise LlmUnavailable("provider error") from None
        reply = _parse(raw, cfg.model)
        served = (reply.model or "").removeprefix("models/")
        if served and served != cfg.model:
            # The provider can alias a pinned ID to a newer model (DV-18): the pin then does not fix the
            # model version, so make it visible to the operator (runbook A8) and re-run verify-live.
            log.warning("provider served model %s for pinned %s", served[:64], cfg.model)
        usage_model = cfg.model                             # charge at the pinned model's price
        self.ledger.record(model=usage_model, user_id=user_id, session=session,
                           prompt_tokens=reply.prompt_tokens, completion_tokens=reply.completion_tokens)
        rec = os.environ.get("LLM_RECORD_DIR")
        if rec:
            Path(rec).mkdir(parents=True, exist_ok=True)
            (Path(rec) / f"{key}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
        return reply


__all__ = ["Llm", "LlmConfig", "LlmReply", "LlmUnavailable", "ToolCall", "set_stub_script", "request_key"]
