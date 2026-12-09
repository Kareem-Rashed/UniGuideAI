"""LLM spend ledger and budgets (C-02, C-14 for T-08; invariant 13). Owner: Mostafa.

Before every model call the wrapper asks `authorize()`; after it, `record()` appends one row to
`llm_usage` (append-only, migration 006). A call is refused (BudgetExceeded -> E_BUDGET) when:

  - the key bucket's total + the worst case for this call would pass LLM_SPEND_CEILING_USD
    (worst case = estimated prompt tokens + max_tokens, priced at the model's rates);
  - the student's tokens today would pass STUDENT_DAILY_TOKENS;
  - the agent session's tokens would pass SESSION_TOKENS;
  - the model has no price entry, the ceiling is 0, or the ledger cannot be read (fail closed).

Prices are USD per 1M tokens, copied from the provider's pricing page on the date in PRICES_CHECKED;
re-check before quoting numbers in the report (IMPLEMENTATION.md §8.1).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from .. import db

log = logging.getLogger("uniguide.ledger")

PRICES_CHECKED = "2026-12-06"
PRICES_PER_MTOK: dict[str, tuple[Decimal, Decimal]] = {
    # model: (input, output). Source: ai.google.dev/gemini-api/docs/pricing, openai.com/api/pricing.
    # Gemini 3.x Flash is charged at its standard rate even while an introductory rate applies,
    # so the ceiling errs on the side of refusing early (DV-12).
    "gemini-2.5-flash": (Decimal("0.30"), Decimal("2.50")),   # retired for new API users (DV-18); kept for tests
    "gemini-3.5-flash": (Decimal("1.50"), Decimal("9.00")),   # output incl. thinking tokens; higher of the published figures
    "gemini-3.8-flash": (Decimal("1.50"), Decimal("7.50")),
    "gpt-4o-mini-2024-07-18": (Decimal("0.15"), Decimal("0.60")),   # M1 model, kept for comparison runs
    "gpt-6-sol": (Decimal("2.00"), Decimal("10.00")),       # agent model (DV-19); OpenAI publishes no dated snapshot, gpt-6-sol is the only one
}
BUCKETS = ("dev", "verify", "demo", "e2e", "eval")
SESSION_TOKENS = 100_000          # ~20 chat turns: each model call re-sends the student's record (~1.5k tokens)
STUDENT_DAILY_TOKENS = 200_000


class BudgetExceeded(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def price(model: str, prompt_tokens: int, completion_tokens: int) -> Decimal:
    if model not in PRICES_PER_MTOK:
        raise BudgetExceeded("unpriced_model")
    pin, pout = PRICES_PER_MTOK[model]
    return (pin * prompt_tokens + pout * completion_tokens) / Decimal(1_000_000)


@dataclass(frozen=True)
class LedgerConfig:
    bucket: str
    ceiling_usd: Decimal

    @classmethod
    def from_env(cls) -> "LedgerConfig":
        bucket = os.environ.get("LLM_KEY_BUCKET", "dev")
        if bucket not in BUCKETS:
            raise BudgetExceeded("bad_bucket")
        try:
            ceiling = Decimal(os.environ.get("LLM_SPEND_CEILING_USD", "0"))
        except Exception:
            raise BudgetExceeded("bad_ceiling") from None
        return cls(bucket, ceiling)


class SpendLedger:
    def __init__(self, *, connect: Callable = db.connect, config: LedgerConfig | None = None) -> None:
        self._connect = connect
        self._config = config

    @property
    def config(self) -> LedgerConfig:
        return self._config or LedgerConfig.from_env()

    def authorize(self, *, model: str, user_id: str, session: str | None,
                  est_prompt_tokens: int, max_tokens: int) -> None:
        cfg = self.config
        if cfg.ceiling_usd <= 0:
            raise BudgetExceeded("ceiling_zero")
        worst = price(model, est_prompt_tokens, max_tokens)
        try:
            with self._connect("spend_ledger") as conn:
                spent, today, in_session = conn.execute(
                    "SELECT coalesce(sum(cost_usd) FILTER (WHERE bucket = %s), 0), "
                    "       coalesce(sum(prompt_tokens + completion_tokens) "
                    "                FILTER (WHERE user_id = %s AND ts >= date_trunc('day', now())), 0), "
                    "       coalesce(sum(prompt_tokens + completion_tokens) "
                    "                FILTER (WHERE agent_session = %s::uuid), 0) "
                    "  FROM llm_usage", (cfg.bucket, user_id, session)).fetchone()
        except Exception:
            log.exception("spend ledger unreadable: refusing the call")
            raise BudgetExceeded("ledger_unreadable") from None
        if Decimal(spent) + worst > cfg.ceiling_usd:
            raise BudgetExceeded("ceiling")
        if int(today) + est_prompt_tokens + max_tokens > STUDENT_DAILY_TOKENS:
            raise BudgetExceeded("student_daily")
        if session is not None and int(in_session) + est_prompt_tokens + max_tokens > SESSION_TOKENS:
            raise BudgetExceeded("session")

    def record(self, *, model: str, user_id: str, session: str | None,
               prompt_tokens: int, completion_tokens: int) -> Decimal:
        cost = price(model, prompt_tokens, completion_tokens)
        with self._connect("spend_ledger") as conn:
            conn.execute(
                "INSERT INTO llm_usage (bucket, model, user_id, agent_session, prompt_tokens, "
                "completion_tokens, cost_usd) VALUES (%s, %s, %s, %s::uuid, %s, %s, %s)",
                (self.config.bucket, model, user_id, session, prompt_tokens, completion_tokens, cost))
        return cost
