"""Student chat (flow 01a) and drop confirmation (C-07). Called only by the Next.js BFF.

POST /v1/chat          {message}                      -> ChatReply
POST /v1/chat/confirm  {confirm_id, decision}          -> ChatReply   (decision: confirm | cancel)

The student and the agent session come from the verified JWT (sub, sid), never from the body.
15 requests/minute per student (C-02).
"""

from __future__ import annotations

import logging
import threading
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints

from ..contracts.errors import ErrorCode
from ..contracts.retrieval import Chunk
from ..harness.loop import Harness
from ..limits.ratelimit import limiter
from ..llm import Llm
from .auth import Principal, require_student
from .errors import ApiError

log = logging.getLogger("uniguide.chat")
router = APIRouter()


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirm_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{16,128}$")]
    decision: Literal["confirm", "cancel"]


class _LazyRetriever:
    """Loads the hash-verified embedder on first use; if it cannot, the turn runs without retrieval."""

    def __init__(self) -> None:
        self._r = None

    def retrieve(self, query: str, student_id: str) -> list[Chunk]:
        if self._r is None:
            from ..indexer.runtime import get_embedder
            from ..retrieval.retriever import PgRetriever
            self._r = PgRetriever(get_embedder())
        return self._r.retrieve(query, student_id)


_harness: Harness | None = None
_lock = threading.Lock()


def harness() -> Harness:
    global _harness
    with _lock:
        if _harness is None:
            _harness = Harness(llm=Llm(), retriever=_LazyRetriever())
        return _harness


def _gate(who: Principal) -> str:
    if not who.session:
        raise ApiError(401, ErrorCode.E_AUTH)
    if not limiter.allow(who.subject):
        raise ApiError(429, ErrorCode.E_RATE_LIMIT)
    return who.session


@router.post("/v1/chat")
def chat(body: ChatIn, who: Principal = Depends(require_student)) -> dict[str, Any]:
    session = _gate(who)
    return harness().run_turn(student_id=who.subject, session=session, message=body.message).to_json()


@router.post("/v1/chat/confirm")
def confirm(body: ConfirmIn, who: Principal = Depends(require_student)) -> dict[str, Any]:
    session = _gate(who)
    return harness().confirm(student_id=who.subject, session=session, confirm_id=body.confirm_id,
                             decision=body.decision).to_json()
