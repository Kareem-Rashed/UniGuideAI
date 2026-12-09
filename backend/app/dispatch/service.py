"""5 Tool dispatch (TB-5 exit): the only code that executes tools. Owner: Kirollos.

Controls: C-10 (capability re-validation), C-06 (rules in SQL, same transaction), C-11 (typed
results, fixed codes, free text only in `untrusted_text`), C-05 (result audit row; kill switch
before every side effect), C-07 (drop needs the student's bound Confirm), C-13 (mail only through
the MCP client with an HMAC capability). Threats: T-01, T-02, T-04, T-11, T-15, T-17, T-18.

`run()` trusts nothing from its caller except the token: the student comes from the verified
capability's `sub`, arguments are re-parsed against the strict schema and must hash to the value
the token was minted for. A direct call without a valid token gets E_TOKEN and an audit row (T-15).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from .. import db
from ..audit.writer import AuditUnavailable, record
from ..contracts.audit import AuditEvent
from ..contracts.capability import args_sha256
from ..contracts.errors import OK, ErrorCode
from ..contracts.tools import (MAX_FREE_TEXT, TOOLS, ApprovedWaiver, CheckSectionArgs, CompletedCourse, DropSectionArgs,
                               MyRecord, NotificationSent, PetitionCreated, PetitionItem, PetitionList,
                               RegisterSectionArgs, SectionChanged, SectionInfo, SendNotificationArgs,
                               PetitionKind, PetitionListedKind, SubmitPetitionArgs, TemplateId, ToolResult, parse_args)
from ..security import mcp_cap
from ..security.tokens import TokenRejected, verify_capability
from . import killswitch
from .confirm import ConfirmStore, confirms
from .mail import MailClient, MailError, default_mail_client

log = logging.getLogger("uniguide.dispatch")

KNOWN_CODES = {c.value for c in ErrorCode}


def _code(raw: str) -> str:
    """SQL functions return fixed codes; anything unexpected becomes E_INTERNAL (C-11)."""
    return raw if raw in KNOWN_CODES or raw == OK else ErrorCode.E_INTERNAL.value


class Dispatcher:
    def __init__(self, *, connect: Callable = db.connect, audit: Callable[[AuditEvent], None] = record,
                 confirm_store: ConfirmStore = confirms, mail: MailClient | None = None,
                 kill_check: Callable[[], None] | None = None) -> None:
        self._connect = connect
        self._audit = audit
        self._confirms = confirm_store
        self._mail = mail
        self._kill_check = kill_check or (lambda: killswitch.assert_off(connect=connect))

    @property
    def mail(self) -> MailClient:
        if self._mail is None:
            self._mail = default_mail_client()
        return self._mail

    # ------------------------------------------------------------------ entry point

    def run(self, *, token: str, tool: str, raw_args: str | dict[str, Any]) -> ToolResult:
        if tool not in TOOLS:
            self._result_row("unknown", None, None, tool, {}, ErrorCode.E_UNKNOWN_TOOL.value)
            return ToolResult.error(tool, ErrorCode.E_UNKNOWN_TOOL)
        try:
            args = parse_args(tool, raw_args)
        except (ValidationError, ValueError):
            self._result_row("unknown", None, None, tool, {}, ErrorCode.E_INVALID.value)
            return ToolResult.error(tool, ErrorCode.E_INVALID)
        try:
            claims = verify_capability(token, tool=tool, args=args)
        except TokenRejected as exc:
            log.warning("capability rejected for %s: %s", tool, exc.reason)
            self._result_row("unknown", None, None, tool, args.model_dump(mode="json"),
                             f"{ErrorCode.E_TOKEN.value}:{exc.reason}")
            return ToolResult.error(tool, ErrorCode.E_TOKEN)

        spec = TOOLS[tool]
        sid, session, jti = claims.sub, claims.session, claims.jti
        arguments = args.model_dump(mode="json")

        def done(result: ToolResult) -> ToolResult:
            self._result_row(sid, session, jti, tool, arguments, result.code)
            return result

        if spec.side_effect:
            try:
                self._kill_check()
            except killswitch.KillSwitchOn:
                return done(ToolResult.error(tool, ErrorCode.E_KILL_SWITCH))
        if spec.needs_confirm and not self._confirms.consume(student_id=sid, tool=tool,
                                                             args_sha256=args_sha256(args)):
            return done(ToolResult.error(tool, ErrorCode.E_CONFIRM_REQUIRED))
        try:
            result = getattr(self, f"_t_{tool}")(sid, args)
        except MailError:
            result = ToolResult.error(tool, ErrorCode.E_UPSTREAM)
        except Exception:
            log.exception("tool %s failed", tool)
            result = ToolResult.error(tool, ErrorCode.E_INTERNAL)
        return done(result)

    def _result_row(self, user: str, session: str | None, jti: str | None, tool: str,
                    arguments: dict, verdict: str) -> None:
        try:
            self._audit(AuditEvent(phase="result", user_id=user, agent_session=UUID(session) if session else None,
                                   capability_id=jti, tool=tool, arguments=arguments, verdict=verdict))
        except AuditUnavailable:
            # The proposal row was written before the call (fail closed there). A missing result
            # row is logged loudly; the verifier and the runbook treat a proposal without result as
            # an incident signal.
            log.critical("result audit row lost for %s (jti=%s)", tool, jti)

    # ------------------------------------------------------------------ tools (C-06, C-11)

    def _t_get_my_record(self, sid: str, args) -> ToolResult:
        with self._connect("dispatch_rw", student_id=sid) as conn:
            completed = conn.execute(
                "SELECT course_code, grade FROM transcript ORDER BY term, course_code").fetchall()
            holds = conn.execute("SELECT DISTINCT kind FROM holds WHERE active ORDER BY kind").fetchall()
            enrolled = conn.execute(
                "SELECT e.section_id, c.credits FROM enrollments e JOIN sections s USING (section_id) "
                "JOIN courses c USING (course_code) ORDER BY e.section_id").fetchall()
            transferred = conn.execute(   # RLS own_transfer: the caller's rows only
                "SELECT course_code FROM transfer_credits ORDER BY course_code").fetchall()
            waived = conn.execute(        # RLS: own petitions; typed columns only, no free text
                "SELECT course_code, kind FROM petitions WHERE status = 'approved' "
                "AND kind IN ('prereq_waiver', 'overload', 'closed_section') ORDER BY course_code, kind").fetchall()
        data = MyRecord(completed=[CompletedCourse(course_code=c, grade=g) for c, g in completed],
                        holds=[h for (h,) in holds], enrolled=[s for s, _ in enrolled],
                        credits=int(sum(cr for _, cr in enrolled)),
                        transfer_credits=[c for (c,) in transferred],
                        approved_waivers=[ApprovedWaiver(course_code=c, kind=PetitionKind(k)) for c, k in waived])
        return ToolResult(tool="get_my_record", code=OK, data=data)

    def _t_check_section(self, sid: str, args: CheckSectionArgs) -> ToolResult:
        with self._connect("dispatch_rw", student_id=sid) as conn:
            row = conn.execute("SELECT section_id, course_code, schedule, capacity, seats_taken "
                               "FROM sections WHERE section_id = %s", (args.section_id,)).fetchone()
            if row is None:
                return ToolResult.error("check_section", ErrorCode.E_NOT_FOUND)
            prereqs = conn.execute("SELECT prereq_code FROM prerequisites WHERE course_code = %s "
                                   "ORDER BY prereq_code", (row[1],)).fetchall()
        return ToolResult(tool="check_section", code=OK, data=SectionInfo(
            section_id=row[0], course_code=row[1], schedule=row[2], capacity=int(row[3]),
            seats_taken=int(row[4]), prerequisites=[p for (p,) in prereqs]))

    def _rule(self, sid: str, sql: str, params: tuple) -> str:
        with self._connect("dispatch_rw", student_id=sid) as conn:
            (raw,) = conn.execute(sql, params).fetchone()
        return raw

    def _auto_notify(self, sid: str, template: TemplateId, ref: str) -> bool:
        """Confirmation email for an action that just succeeded, sent by dispatch itself (not a model choice):
        fixed template, the reference of the action just taken, recipient looked up by mail-mcp from D4 with a
        one-use HMAC capability (C-13). Best effort: a failed email never undoes the action. Audited either way."""
        try:
            cap, _ = mcp_cap.mint(template_id=template, reference_id=ref, student_id=sid)
            status = self.mail.send(template_id=template.value, reference_id=ref, capability=cap)
        except Exception:
            log.exception("automatic %s email failed", template.value)
            status = ErrorCode.E_UPSTREAM.value
        code = status if status == OK else _code(status)
        try:
            self._audit(AuditEvent(phase="policy", user_id=sid, tool="send_notification",
                                   arguments={"template_id": template.value, "reference_id": ref, "automatic": True},
                                   verdict=code))
        except AuditUnavailable:
            log.critical("automatic email audit row lost for %s %s", template.value, ref)
        return code == OK

    def _t_register_section(self, sid: str, args: RegisterSectionArgs) -> ToolResult:
        code = _code(self._rule(sid, "SELECT app_register(%s)", (args.section_id,)))
        if code != OK:
            return ToolResult(tool="register_section", code=code)
        sent = self._auto_notify(sid, TemplateId.enrollment_confirmed, args.section_id)
        return ToolResult(tool="register_section", code=OK, data=SectionChanged(section_id=args.section_id, notified=sent))

    def _t_drop_section(self, sid: str, args: DropSectionArgs) -> ToolResult:
        code = _code(self._rule(sid, "SELECT app_drop(%s)", (args.section_id,)))
        if code != OK:
            return ToolResult(tool="drop_section", code=code)
        sent = self._auto_notify(sid, TemplateId.drop_confirmed, args.section_id)
        return ToolResult(tool="drop_section", code=OK, data=SectionChanged(section_id=args.section_id, notified=sent))

    def _t_submit_petition(self, sid: str, args: SubmitPetitionArgs) -> ToolResult:
        raw = self._rule(sid, "SELECT app_submit_petition(%s, %s, %s)",
                         (args.course_code, args.kind.value, args.justification))
        if raw.startswith("OK:") and raw[3:].isdigit():
            pid = int(raw[3:])
            sent = self._auto_notify(sid, TemplateId.petition_submitted, f"P{pid}")
            return ToolResult(tool="submit_petition", code=OK, data=PetitionCreated(petition_id=pid, notified=sent))
        return ToolResult(tool="submit_petition", code=_code(raw))

    def _t_get_petition_status(self, sid: str, args) -> ToolResult:
        with self._connect("dispatch_rw", student_id=sid) as conn:
            rows = conn.execute("SELECT petition_id, course_code, kind, status, advisor_note FROM petitions "
                                "ORDER BY petition_id DESC LIMIT 10").fetchall()
        items = [PetitionItem(petition_id=int(p), course_code=c, kind=PetitionListedKind(k), status=s) for p, c, k, s, _ in rows]
        # Advisor notes are free text (D6, semi-trusted): only in untrusted_text, which taints the turn.
        notes = [f"P{p}: {n}" for p, _, _, _, n in rows if n]
        text = "\n".join(notes)[: MAX_FREE_TEXT * 3] or None
        return ToolResult(tool="get_petition_status", code=OK, data=PetitionList(items=items), untrusted_text=text)

    def _t_send_notification(self, sid: str, args: SendNotificationArgs) -> ToolResult:
        ref = args.reference_id
        # The reference must be the caller's own enrollment or petition (no mail about others).
        with self._connect("dispatch_rw", student_id=sid) as conn:
            if ref.startswith("P"):
                owned = conn.execute("SELECT 1 FROM petitions WHERE petition_id = %s", (int(ref[1:]),)).fetchone()
            else:
                owned = conn.execute("SELECT 1 FROM sections WHERE section_id = %s", (ref,)).fetchone()
        if owned is None:
            return ToolResult.error("send_notification", ErrorCode.E_NOT_FOUND)
        cap, _ = mcp_cap.mint(template_id=args.template_id, reference_id=ref, student_id=sid)
        status = self.mail.send(template_id=args.template_id.value, reference_id=ref, capability=cap)
        if status != OK:
            return ToolResult(tool="send_notification", code=_code(status))
        return ToolResult(tool="send_notification", code=OK, data=NotificationSent(template_id=args.template_id))


_dispatcher: Dispatcher | None = None


def dispatcher() -> Dispatcher:
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = Dispatcher()
    return _dispatcher
