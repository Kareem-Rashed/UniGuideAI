"""4.1 Context builder (contract 6; C-09 model-level, taint for C-10). Owner: Kirollos.

Builds the provider message list in the fixed segment order 22 -> 26:
    22 system prompt (+ tool schemas, sent as the `tools` parameter)
    23 the student's message
    24 top-5 retrieved chunks, each wrapped with its stored source (never content-derived)
    25 tool results (appended by the loop as role=tool messages, wrapped)
    26 session memory summary (model-written, wrapped)
and computes the turn's taint: a syllabus chunk in 24, or any free-text / tainting tool result in
25, marks the turn tainted (invariant 5). Taint only ever goes from clean to tainted within a turn.
"""

from __future__ import annotations

import json

from ..contracts.context import TurnTaint, _neutralize, wrap_memory, wrap_retrieved, wrap_tool_result
from ..contracts.retrieval import Chunk
from ..contracts.tools import TOOLS, ToolResult
from .prompt import SYSTEM_PROMPT


def initial_messages(user_message: str, chunks: list[Chunk], memory: str | None,
                     taint: TurnTaint) -> list[dict]:
    parts = [f"<user_message>{_neutralize(user_message)}</user_message>"]
    if chunks:
        parts.append("\n".join(wrap_retrieved(c.source, c.chunk_id, c.content) for c in chunks))
    for c in chunks:
        if c.source == "syllabus":
            taint.mark(f"retrieved:syllabus:{c.chunk_id}")
    if memory:
        parts.append(wrap_memory(memory))
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "\n\n".join(parts)}]


def tool_message(call_id: str, result: ToolResult, taint: TurnTaint) -> dict:
    spec = TOOLS.get(result.tool)
    if result.untrusted_text or (spec is not None and spec.taints_turn and result.ok):
        taint.mark(f"tool:{result.tool}")
    typed = json.dumps({"code": result.code,
                        "data": result.data.model_dump(mode="json") if result.data else None},
                       separators=(",", ":"))
    return {"role": "tool", "tool_call_id": call_id,
            "content": wrap_tool_result(result.tool, typed, result.untrusted_text)}
