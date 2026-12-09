"""7 Manage petitions: queue + decision (R10, C-07 for T-01/T-04; C-01 for T-03; C-05). Owner: Kareem.

- Runs as `advisor_rw` with app.current_advisor_id from the advisor's verified JWT. RLS limits the
  queue to the advisor's own advisees; app_decide_petition() re-checks it in SQL.
- The comparison shown to the advisor is built from contract-5 fields only (course code, hours,
  topic IDs mapped to the fixed labels, confidence), never from raw syllabus text or model prose.
  Matched / missing topics and the equivalency are measured against course_topics (008_transfer.sql).
  A transfer_credit petition is compared with the syllabus it names; other kinds use the student's latest.
- Justifications and notes are untrusted free text: returned as plain strings for the sanitizer
  (C-01), never as HTML.
- Every decision writes a 'human' audit row naming the advisor as approver, before the decision.
- After a decision lands, the student is emailed the fixed `petition_decided` template (only the petition
  number is filled in). This is the one mail path outside the agent: the backend mints the same one-use
  mail-mcp capability, bound to the petition's owner (read from the database, never from the request) and
  that petition. It is best-effort: a failed email or an ON kill switch never undoes the decision, and the
  outcome is audited.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from .. import db
from ..audit.writer import record
from ..contracts.audit import AuditEvent
from ..contracts.errors import OK, ErrorCode
from ..contracts.tools import TemplateId
from ..dispatch import killswitch
from ..dispatch.mail import MailError, default_mail_client
from ..security import mcp_cap

log = logging.getLogger("uniguide.advisor")

KNOWN = {c.value for c in ErrorCode}


def queue(advisor_id: str, *, connect: Callable = db.connect) -> list[dict]:
    with connect("advisor_rw", advisor_id=advisor_id) as conn:
        rows = conn.execute(
            "SELECT petition_id, student_id, course_code, kind, status, justification, created_at, syllabus_id "
            "  FROM petitions ORDER BY (status = 'open') DESC, created_at DESC LIMIT 200").fetchall()
        labels = dict(conn.execute("SELECT topic_id, label FROM topics").fetchall())
        syl = conn.execute(
            "SELECT syllabus_id, owner_student_id, course_code, credit_hours::float, topics_covered, "
            "       match_confidence::float FROM syllabi ORDER BY created_at").fetchall()
        course_topics: dict[str, list[str]] = {}
        for course, topic in conn.execute("SELECT course_code, topic_id FROM course_topics ORDER BY topic_id").fetchall():
            course_topics.setdefault(course, []).append(topic)
    by_id = {int(r[0]): r[2:] for r in syl}
    latest = {r[1]: r[2:] for r in syl}            # ordered by created_at, so the last one wins
    out = []
    for pid, sid, course, kind, status, just, created, syllabus_id in rows:
        comp = None
        picked = by_id.get(int(syllabus_id)) if syllabus_id is not None else latest.get(sid)
        if picked is not None:
            code, hours, topics, conf = picked
            wanted = course_topics.get(course, [])
            covered = set(topics)
            comp = {"external_course_code": code, "credit_hours": hours,
                    "matched_topics": [labels.get(t, t) for t in (wanted or topics) if t in covered],
                    "missing_topics": [labels.get(t, t) for t in wanted if t not in covered],
                    "match_confidence": conf,
                    "equivalency": round(len([t for t in wanted if t in covered]) / len(wanted), 3) if wanted else None}
        out.append({"petition_id": int(pid), "student": sid, "course_code": course, "kind": kind,
                    "status": status, "justification": just, "created_at": created.isoformat(),
                    "comparison": comp})
    return out


def email_decision(student_id: str, petition_id: int, *, connect: Callable = db.connect) -> str:
    """Send `petition_decided` for P<petition_id> to its owner. Returns "OK" or a fixed error code."""
    try:
        killswitch.assert_off(connect=connect)
    except killswitch.KillSwitchOn:
        return ErrorCode.E_KILL_SWITCH.value
    ref = f"P{petition_id}"
    try:
        cap, _ = mcp_cap.mint(template_id=TemplateId.petition_decided, reference_id=ref, student_id=student_id)
        status = default_mail_client().send(template_id=TemplateId.petition_decided.value, reference_id=ref,
                                            capability=cap)
    except MailError:
        return ErrorCode.E_UPSTREAM.value
    except Exception:
        log.exception("decision email failed")
        return ErrorCode.E_UPSTREAM.value
    return status if status == OK or status in KNOWN else ErrorCode.E_UPSTREAM.value


def decide(advisor_id: str, petition_id: int, decision: str, note: str | None, *,
           connect: Callable = db.connect, audit: Callable[[AuditEvent], None] = record,
           notify: Callable[..., str] = email_decision) -> str:
    if decision not in ("approved", "rejected"):
        return ErrorCode.E_INVALID.value
    audit(AuditEvent(phase="human", user_id=advisor_id, tool="decide_petition",
                     arguments={"petition_id": petition_id, "decision": decision, "note": note or ""},
                     verdict=f"requested:{decision}", approver=advisor_id))
    with connect("advisor_rw", advisor_id=advisor_id) as conn:
        (raw,) = conn.execute("SELECT app_decide_petition(%s, %s, %s)", (petition_id, decision, note)).fetchone()
        owner = None
        if raw == OK:   # RLS: an advisor sees only their own advisees' petitions
            row = conn.execute("SELECT student_id FROM petitions WHERE petition_id = %s", (petition_id,)).fetchone()
            owner = row[0] if row else None
    code = raw if raw in KNOWN or raw == OK else ErrorCode.E_INTERNAL.value
    audit(AuditEvent(phase="human", user_id=advisor_id, tool="decide_petition",
                     arguments={"petition_id": petition_id}, verdict=code if code != OK else decision,
                     approver=advisor_id))
    if code == OK and owner:
        sent = notify(owner, petition_id, connect=connect)
        audit(AuditEvent(phase="human", user_id=advisor_id, tool="send_notification",
                         arguments={"template_id": TemplateId.petition_decided.value, "reference_id": f"P{petition_id}"},
                         verdict=sent, approver=advisor_id))
    return code
