"""1 Q-LLM parser — the quarantined reader (R8, C-08, C-16). Owner: Kirollos (extraction: Kareem).

Runs inside TB-4: no tools, no outbound network (`internal: true`), no secrets, read-only FS,
non-root. It is the ONLY component that ever reads raw syllabus text (invariant 4).

Flow (M1 §2.3): bytes in -> page/size checks -> PyMuPDF text-only extraction with hidden-text
stripping -> Qwen2.5-1.5B-Instruct (offline, safetensors, hash-verified) with a fixed instruction
and schema-constrained decoding -> SyllabusExtraction JSON out. Anything that fails validation is
discarded and the upload is marked failed. Raw text is never returned, logged or stored.

QLLM_MODE=stub (default; tests, CI) returns a fixed object. QLLM_MODE=model runs model_inference.py.
"""

from __future__ import annotations

import os

from syllabus_schema import SyllabusExtraction, validate_extraction
from text_extract import Rejected, extract_text

QLLM_MODE = os.environ.get("QLLM_MODE", "stub")   # stub | model


class ExtractionFailed(Exception):
    """Raised for any violation. `code` is a fixed error code; no detail about the content."""

    def __init__(self, code: str = "E_SCHEMA") -> None:
        super().__init__(code)
        self.code = code


def extract(document: bytes, allowed_topics: frozenset[str]) -> SyllabusExtraction:
    # 1. File checks + text-only extraction with hidden-text stripping (text_extract.py, Kareem).
    #    Runs in stub mode too, so size/type/page limits and stripping are always enforced.
    try:
        text = extract_text(document)
    except Rejected as exc:
        raise ExtractionFailed(exc.code) from None
    if not text:
        raise ExtractionFailed("E_FILE_EMPTY")
    # 2. Q-LLM over `text` only (Kirollos). Raw text never leaves this function.
    if QLLM_MODE == "stub":
        raw = {"course_code": "SEC 201", "credit_hours": 3.0, "topics_covered": [], "match_confidence": 0.0}
    elif QLLM_MODE == "model":
        from model_inference import GenerationRejected, run_model   # lazy: stub mode never imports torch

        try:
            raw = run_model(text, allowed_topics)
        except GenerationRejected:
            raise ExtractionFailed("E_SCHEMA") from None
        # ModelUnavailable (missing/tampered model) is not an extraction failure: it propagates and the
        # endpoint answers 500 E_INTERNAL without any detail.
    else:
        raise RuntimeError("QLLM_MODE must be stub or model")
    # 3. Schema + topic-list check (contract 5). Anything else is discarded.
    try:
        return validate_extraction(raw, allowed_topics)
    except ValueError:   # includes pydantic ValidationError
        raise ExtractionFailed("E_SCHEMA") from None
