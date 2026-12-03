"""Syllabus extraction schema (contract 5, owners: Kareem + Kirollos). Frozen at end of Phase 0.

The ONLY thing allowed out of the quarantined Q-LLM (invariant 4, C-08). No prose fields.
Anything that does not validate is discarded and the upload is marked failed.
The qllm_worker keeps a byte-identical copy of this file; tests/unit/test_contracts.py checks
that both produce the same JSON schema.
"""

from __future__ import annotations

import json
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

EXTERNAL_COURSE_RE = r"^[A-Z]{2,5}[ -]?[0-9]{3,4}[A-Z]?$"   # same as the D1 CHECK constraint
TOPIC_ID_RE = r"^T[0-9]{3}$"

TopicId = Annotated[str, StringConstraints(pattern=TOPIC_ID_RE)]


class SyllabusExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    course_code: Annotated[str, StringConstraints(pattern=EXTERNAL_COURSE_RE)]
    credit_hours: Annotated[float, Field(ge=0, le=6, multiple_of=0.5)]
    topics_covered: Annotated[list[TopicId], Field(max_length=50)]
    match_confidence: Annotated[float, Field(ge=0, le=1)]

    @field_validator("topics_covered")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("duplicate topic IDs")
        return v


def validate_extraction(raw: str | dict, allowed_topics: frozenset[str]) -> SyllabusExtraction:
    """Schema check (strict JSON mode) plus membership in the fixed NVTU topic list.
    Raises ValueError (pydantic's ValidationError is a subclass) on any violation."""
    text = raw if isinstance(raw, str) else json.dumps(raw)
    parsed = SyllabusExtraction.model_validate_json(text)
    unknown = set(parsed.topics_covered) - allowed_topics
    if unknown:
        raise ValueError("topic IDs not in the NVTU list")
    return parsed
