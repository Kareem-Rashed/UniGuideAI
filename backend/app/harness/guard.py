"""4.3 Policy guard: the model proposes, this code decides (C-10; invariants 1, 2, 5). Owner: Kirollos.

For every model-proposed call, in order:
  1. step limit (<= 5 per turn)                                   -> E_STEP_LIMIT
  2. tool exists (no approval/override tool exists at all)        -> E_UNKNOWN_TOOL
  3. arguments validate against the strict schema                 -> E_INVALID
  4. role/step allow-list (M1 §9.3): students only; register and
     drop denied in tainted turns                                 -> E_DENIED / E_TAINTED
  5. send_notification: only for an action that succeeded in this
     session with the matching template and reference; in a
     tainted turn petition templates only                         -> E_DENIED
  6. drop_section: the student must be enrolled in that section
     (read under RLS as dispatch_rw; unreadable = deny)           -> E_NOT_ENROLLED / E_INTERNAL
     otherwise no token; a Confirm bound to the exact call is
     created and the student must press it in the chat           -> E_CONFIRM_REQUIRED
     (app_drop checks enrollment again when the drop runs)
  7. otherwise mint a 60 s capability token for exactly this call.
Every decision writes a 'proposal' audit row first; if that row cannot be written the call is
denied (fail closed). The guard never reads session memory or model prose when deciding; its only data read is the
enrollment check in step 6.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from pydantic import ValidationError

from .. import db
from ..audit.writer import AuditUnavailable, record
from ..contracts.audit import AuditEvent
from ..contracts.capability import args_sha256
from ..contracts.errors import ErrorCode
from ..contracts.tools import TOOLS, TemplateId, ToolResult, parse_args
from ..dispatch.confirm import ConfirmStore, confirms
from ..security.tokens import mint_capability

MAX_STEPS = 5
PETITION_TEMPLATES = {TemplateId.petition_submitted.value, TemplateId.petition_decided.value}


@dataclass
class SessionState:
    """Per agent session. Facts come only from typed dispatch results, never from model text."""
    earned: set[tuple[str, str]] = field(default_factory=set)   # (template_id, reference_id)

    def learn(self, result: ToolResult, args: dict) -> None:
        if not result.ok:
            return
        if result.tool == "send_notification":
            self.earned.discard((args["template_id"], args["reference_id"]))   # one email per action
            return
        if result.data is None:
            return
        d = result.data.model_dump(mode="json")
        if d.get("notified"):
            return            # dispatch already sent the confirmation: nothing for the model to (re)send
        if result.tool == "register_section":
            self.earned.add(("enrollment_confirmed", d["section_id"]))
        elif result.tool == "drop_section":
            self.earned.add(("drop_confirmed", d["section_id"]))
        elif result.tool == "submit_petition":
            self.earned.add(("petition_submitted", f"P{d['petition_id']}"))
        elif result.tool == "get_petition_status":
            for it in d["items"]:
                if it["status"] != "open":
                    self.earned.add(("petition_decided", f"P{it['petition_id']}"))


_states: dict[str, SessionState] = {}
_states_lock = threading.Lock()


def session_state(session: str) -> SessionState:
    with _states_lock:
        if len(_states) > 10_000:
            _states.clear()
        return _states.setdefault(session, SessionState())


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    code: str                      # "allowed" or an E_* code
    token: str | None = None
    args: dict | None = None
    confirm_id: str | None = None


log = logging.getLogger("uniguide.guard")


def is_enrolled(student_id: str, section_id: str) -> bool:
    """Is the caller enrolled in this section? RLS on dispatch_rw limits the read to the caller's own rows."""
    with db.connect("dispatch_rw", student_id=student_id) as conn:
        return conn.execute("SELECT 1 FROM enrollments WHERE section_id = %s", (section_id,)).fetchone() is not None


class PolicyGuard:
    def __init__(self, *, audit=record, confirm_store: ConfirmStore = confirms,
                 enrolled: Callable[[str, str], bool] = is_enrolled) -> None:
        self._audit = audit
        self._confirms = confirm_store
        self._enrolled = enrolled

    def decide(self, *, student_id: str, role: str, session: str, tool: str, raw_args: str,
               tainted: bool, step: int, state: SessionState) -> Verdict:
        args_obj = None
        if step > MAX_STEPS:
            code = ErrorCode.E_STEP_LIMIT
        elif tool not in TOOLS:
            code = ErrorCode.E_UNKNOWN_TOOL
        else:
            try:
                args_obj = parse_args(tool, raw_args)
                code = None
            except (ValidationError, ValueError):
                code = ErrorCode.E_INVALID
        if code is None and role != "student":
            code = ErrorCode.E_DENIED
        spec = TOOLS.get(tool)
        if code is None and tainted and spec.denied_when_tainted:
            code = ErrorCode.E_TAINTED
        if code is None and tool == "send_notification":
            a = args_obj.model_dump(mode="json")
            if (a["template_id"], a["reference_id"]) not in state.earned:
                code = ErrorCode.E_DENIED
            elif tainted and a["template_id"] not in PETITION_TEMPLATES:
                code = ErrorCode.E_DENIED

        if code is None and tool == "drop_section":
            # A Confirm for a section the student is not in would only lead to a failed drop: say so now.
            try:
                if not self._enrolled(student_id, args_obj.section_id):
                    code = ErrorCode.E_NOT_ENROLLED
            except Exception:
                log.exception("enrollment check failed: denying the drop proposal")
                code = ErrorCode.E_INTERNAL

        args = args_obj.model_dump(mode="json") if args_obj is not None else {"_raw": str(raw_args)[:500]}
        if code is None and spec.needs_confirm:
            cid = self._confirms.request(student_id=student_id, session=session, tool=tool,
                                         args_sha256=args_sha256(args_obj), args=args)
            return self._decided(student_id, session, tool, args, ErrorCode.E_CONFIRM_REQUIRED.value,
                                 Verdict(False, ErrorCode.E_CONFIRM_REQUIRED.value, args=args, confirm_id=cid))
        if code is not None:
            return self._decided(student_id, session, tool, args, code.value, Verdict(False, code.value, args=args))

        token, claims = mint_capability(student_id=student_id, tool=tool, args=args_obj, session=session)
        return self._decided(student_id, session, tool, args, "allowed",
                             Verdict(True, "allowed", token=token, args=args), jti=claims.jti)

    def mint_confirmed(self, *, student_id: str, session: str, tool: str, args: dict) -> Verdict:
        """After the student's own Confirm (POST /v1/chat/confirm): mint for exactly the stored call."""
        args_obj = parse_args(tool, args)
        token, claims = mint_capability(student_id=student_id, tool=tool, args=args_obj, session=session)
        return self._decided(student_id, session, tool, args, "allowed:confirmed",
                             Verdict(True, "allowed", token=token, args=args), jti=claims.jti)

    def _decided(self, sid, session, tool, args, verdict_text, verdict: Verdict, jti=None) -> Verdict:
        try:
            self._audit(AuditEvent(phase="proposal", user_id=sid, agent_session=UUID(session),
                                   capability_id=jti, tool=tool[:64], arguments=args,
                                   verdict=verdict_text if verdict_text.startswith("allowed") else f"denied:{verdict_text}"))
        except AuditUnavailable:
            return Verdict(False, ErrorCode.E_INTERNAL.value, args=args)
        return verdict
