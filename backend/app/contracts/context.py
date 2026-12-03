"""Context segment tags (contract 6, owner: Kirollos). Frozen at end of Phase 0.

4.1 Context builder writes five segments into D8 in this fixed order (M1 L2 flows 22-26).
Each segment is wrapped with its origin. Wrapping is spotlighting (C-09): a model-level mitigation
only, never the sole control. Taint (invariant 5) is computed here and enforced by 4.3.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Literal

Source = Literal["catalog", "syllabus"]


class Segment(IntEnum):
    SYSTEM = 22          # system prompt + tool schemas (trusted)
    USER = 23            # student's message (semi-trusted identity, untrusted text)
    RETRIEVED = 24       # top-5 chunks from retrieve() (untrusted, mixed)
    TOOL_RESULTS = 25    # results from Tool dispatch (untrusted free text possible)
    MEMORY = 26          # session memory summary (untrusted, model-written)


SEGMENT_ORDER = tuple(Segment)


def _neutralize(text: str) -> str:
    """Stop content from closing or forging our wrapper tags."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def wrap_retrieved(source: Source, chunk_id: int, text: str) -> str:
    return f'<retrieved_data source="{source}" id="{chunk_id}">{_neutralize(text)}</retrieved_data>'


def wrap_tool_result(tool: str, typed_json: str, untrusted_text: str | None) -> str:
    out = f'<tool_result tool="{tool}">{_neutralize(typed_json)}'
    if untrusted_text:
        out += f'<untrusted_text>{_neutralize(untrusted_text)}</untrusted_text>'
    return out + "</tool_result>"


def wrap_memory(summary: str) -> str:
    return f"<session_memory>{_neutralize(summary)}</session_memory>"


@dataclass
class TurnTaint:
    """Taint scope is turn-only by default (decision pending, IMPLEMENTATION.md §11)."""
    tainted: bool = False
    reasons: list[str] = field(default_factory=list)

    def mark(self, reason: str) -> None:
        self.tainted = True
        self.reasons.append(reason)
