"""4.2 Model loop (R1; ReAct split into propose / decide / execute). Owner: Kirollos.

One user turn:
    retrieve (filter inside the query) + memory -> context (22-26) -> up to 5 model steps.
    Each step: model proposes tool calls -> 4.3 guard decides -> 5 dispatch executes allowed ones ->
    wrapped results go back into context (taint updated) -> next step, until the model answers.
A drop proposal ends the turn with a pending Confirm for the student. Budget, provider and step
limits end the turn with a fixed code. Model output is returned as untrusted Markdown; the
frontend sanitizer is the only renderer (C-01).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from ..contracts.context import TurnTaint
from ..contracts.errors import ErrorCode
from ..contracts.retrieval import Retriever
from ..contracts.tools import ToolResult, openai_tool_schemas
from ..dispatch.service import Dispatcher, dispatcher
from ..limits.ledger import BudgetExceeded
from ..llm import Llm, LlmUnavailable
from .context import initial_messages, tool_message
from .guard import MAX_STEPS, PolicyGuard, SessionState, session_state
from .memory import SessionMemory

log = logging.getLogger("uniguide.loop")

FALLBACK = {
    ErrorCode.E_BUDGET.value: "Usage limit reached. Please try again later.",
    ErrorCode.E_UPSTREAM.value: "The assistant is unavailable right now. Please try again later.",
    ErrorCode.E_STEP_LIMIT.value: "I stopped before finishing this request. Please ask again more specifically.",
    ErrorCode.E_INTERNAL.value: "Something went wrong.",
}


@dataclass
class TurnResult:
    reply_markdown: str
    tool_events: list[dict] = field(default_factory=list)
    pending_confirm: dict | None = None
    tainted: bool = False

    def to_json(self) -> dict:
        return {"reply_markdown": self.reply_markdown, "tool_events": self.tool_events,
                "pending_confirm": self.pending_confirm, "tainted": self.tainted}


class Harness:
    def __init__(self, *, llm: Llm, retriever: Retriever | None, guard: PolicyGuard | None = None,
                 dispatch: Dispatcher | None = None, memory: SessionMemory | None = None) -> None:
        self.llm = llm
        self.retriever = retriever
        self.guard = guard or PolicyGuard()
        self.dispatch = dispatch or dispatcher()
        self.memory = memory or SessionMemory()
        self.tools = openai_tool_schemas()

    def _retrieve(self, message: str, student_id: str):
        if self.retriever is None:
            return []
        try:
            return self.retriever.retrieve(message, student_id)
        except Exception:
            log.exception("retrieval failed; continuing without retrieved context")
            return []

    def run_turn(self, *, student_id: str, session: str, message: str, role: str = "student") -> TurnResult:
        taint = TurnTaint()
        state: SessionState = session_state(session)
        chunks = self._retrieve(message, student_id)
        mem = self.memory.load(student_id, session)
        messages = initial_messages(message, chunks, mem, taint)
        out = TurnResult(reply_markdown="")

        for step in range(1, MAX_STEPS + 2):
            try:
                reply = self.llm.complete(messages, self.tools, user_id=student_id, session=session)
            except BudgetExceeded:
                return self._end(out, ErrorCode.E_BUDGET, taint)
            except LlmUnavailable:
                return self._end(out, ErrorCode.E_UPSTREAM, taint)
            if not reply.tool_calls:
                out.reply_markdown = (reply.content or "").strip()[:8000]
                out.tainted = taint.tainted
                if not taint.tainted and out.reply_markdown:
                    self.memory.save(student_id, session, mem, out.reply_markdown)
                return out
            if step > MAX_STEPS:
                out.tool_events.append({"tool": reply.tool_calls[0].name[:64], "code": ErrorCode.E_STEP_LIMIT.value})
                return self._end(out, ErrorCode.E_STEP_LIMIT, taint)

            messages.append({"role": "assistant", "content": reply.content, "tool_calls": [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                for c in reply.tool_calls]})
            for call in reply.tool_calls:
                v = self.guard.decide(student_id=student_id, role=role, session=session, tool=call.name,
                                      raw_args=call.arguments, tainted=taint.tainted, step=step, state=state)
                if v.allowed:
                    result = self.dispatch.run(token=v.token, tool=call.name, raw_args=v.args)
                    state.learn(result, v.args)
                else:
                    result = ToolResult(tool=call.name[:64], code=v.code)
                    if v.confirm_id:
                        out.pending_confirm = {"confirm_id": v.confirm_id, "tool": call.name,
                                               "section_id": v.args["section_id"]}
                out.tool_events.append({"tool": result.tool, "code": result.code})
                messages.append(tool_message(call.id, result, taint))
            if out.pending_confirm:
                out.reply_markdown = (f"Please confirm that you want to drop "
                                      f"**{out.pending_confirm['section_id']}**. Nothing has been dropped yet.")
                out.tainted = taint.tainted
                return out
        return self._end(out, ErrorCode.E_STEP_LIMIT, taint)

    def _end(self, out: TurnResult, code: ErrorCode, taint: TurnTaint) -> TurnResult:
        out.reply_markdown = FALLBACK[code.value]
        if not any(e["code"] == code.value for e in out.tool_events):
            out.tool_events.append({"tool": "assistant", "code": code.value})
        out.tainted = taint.tainted
        return out

    # ------------------------------------------------------------------ student Confirm (C-07)

    def confirm(self, *, student_id: str, session: str, confirm_id: str, decision: str) -> TurnResult:
        store = self.guard._confirms
        if decision == "cancel":
            ok = store.cancel(confirm_id, student_id=student_id, session=session)
            return TurnResult("Okay, nothing was dropped." if ok else "That confirmation has expired.",
                              [] if ok else [{"tool": "drop_section", "code": ErrorCode.E_NOT_FOUND.value}])
        pending = store.approve(confirm_id, student_id=student_id, session=session)
        if pending is None:
            return TurnResult("That confirmation has expired or is not yours. Nothing was dropped.",
                              [{"tool": "drop_section", "code": ErrorCode.E_NOT_FOUND.value}])
        v = self.guard.mint_confirmed(student_id=student_id, session=session, tool=pending.tool, args=pending.args)
        if not v.allowed:
            return TurnResult(FALLBACK[ErrorCode.E_INTERNAL.value], [{"tool": pending.tool, "code": v.code}])
        result = self.dispatch.run(token=v.token, tool=pending.tool, raw_args=pending.args)
        session_state(session).learn(result, pending.args)
        msg = (f"Dropped **{pending.args['section_id']}**." if result.ok
               else f"The drop did not go through ({result.code}).")
        return TurnResult(msg, [{"tool": pending.tool, "code": result.code}])


def summarize_events(events: list[dict]) -> str:
    return json.dumps(events)
