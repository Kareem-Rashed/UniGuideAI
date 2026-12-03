"""retrieve() contract (contract 7, owner: Kareem). Frozen at end of Phase 0.

retrieve(query, student_id) returns at most 5 chunks. The filter
`source = 'catalog' OR owner_student_id = student_id` runs inside the vector query via RLS on the
`retriever` role (invariant 7); the caller passes only the verified student ID and cannot add,
remove or loosen filters. student_id comes from the verified token, never from model output.
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict

from .context import Source

TOP_K = 5


class Chunk(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    chunk_id: int
    source: Source          # set by the indexer from the originating store, never from content
    ref_id: str
    content: str


class Retriever(Protocol):
    def retrieve(self, query: str, student_id: str) -> list[Chunk]: ...


class StubRetriever:
    """Deterministic stand-in until the real indexer lands (Day 3)."""

    def __init__(self, chunks: list[Chunk] | None = None) -> None:
        self._chunks = chunks or []

    def retrieve(self, query: str, student_id: str) -> list[Chunk]:
        return self._chunks[:TOP_K]
