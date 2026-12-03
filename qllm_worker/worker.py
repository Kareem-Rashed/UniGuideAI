"""1 Q-LLM parser — the quarantined reader (R8, C-08, C-16). Owner: Kirollos (extraction: Kareem).

Runs inside TB-4: no tools, no outbound network (`internal: true`), no secrets, read-only FS,
non-root. It is the ONLY component that ever reads raw syllabus text (invariant 4).

Flow (M1 §2.3): bytes in -> page/size checks -> PyMuPDF text-only extraction with hidden-text
stripping -> Qwen2.5-1.5B-Instruct (offline, safetensors, hash-verified) with a fixed instruction
and schema-constrained decoding -> SyllabusExtraction JSON out. Anything that fails validation is
discarded and the upload is marked failed. Raw text is never returned, logged or stored.

Day 1 skeleton: the model path is stubbed so other modules can integrate against the contract.
"""

from __future__ import annotations

import os

from syllabus_schema import SyllabusExtraction, validate_extraction

MAX_BYTES = 2 * 1024 * 1024
MAX_PAGES = 20
QLLM_MODE = os.environ.get("QLLM_MODE", "stub")   # stub | model


class ExtractionFailed(Exception):
    """Raised for any violation. Carries no detail about the content."""


def extract(document: bytes, allowed_topics: frozenset[str]) -> SyllabusExtraction:
    if len(document) > MAX_BYTES:
        raise ExtractionFailed
    if QLLM_MODE == "stub":
        raw = {"course_code": "SEC 201", "credit_hours": 3.0, "topics_covered": [], "match_confidence": 0.0}
    else:
        raise NotImplementedError("Day 3: PyMuPDF extraction + Qwen inference (plan.md)")
    try:
        return validate_extraction(raw, allowed_topics)
    except ValueError as exc:   # includes pydantic ValidationError
        raise ExtractionFailed from exc
