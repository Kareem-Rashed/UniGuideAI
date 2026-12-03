"""Runtime configuration from environment variables only (secrets never in the repo)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal


def _env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"missing required environment variable {name}")
    return value


@dataclass(frozen=True)
class Settings:
    env: str
    llm_mode: Literal["live", "replay", "stub"]
    llm_spend_ceiling_usd: float
    database_host: str
    database_name: str

    @classmethod
    def from_env(cls) -> "Settings":
        mode = _env("LLM_MODE", "stub")
        if mode not in ("live", "replay", "stub"):
            raise RuntimeError("LLM_MODE must be live, replay or stub")
        return cls(
            env=_env("UNIGUIDE_ENV", "dev"),
            llm_mode=mode,  # type: ignore[arg-type]
            llm_spend_ceiling_usd=float(_env("LLM_SPEND_CEILING_USD", "0")),
            database_host=_env("DB_HOST", "postgres"),
            database_name=_env("DB_NAME", "uniguide"),
        )
