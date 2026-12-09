"""A student's own status page: standing, registered courses, completed courses, eligible courses (read only).

`build_record` is a pure function over rows the caller already read through row-level security
(role dispatch_rw, app.current_student_id set), so it can only ever describe the signed-in student.
Eligibility mirrors the rule in db/migrations/002_rules.sql `app_register`: not already enrolled, no passing
attempt yet, every prerequisite met with grade points >= the prerequisite's minimum, and an open seat.
The database function stays the control of record; this page only explains what it would say.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

CREDIT_LIMIT = 18                       # app_register: more than 18 credits needs an approved overload petition
NOT_PASSED = {"F", "W"}                 # grades that earn no credit
TERM_ORDER = {"S": 0, "U": 1, "F": 2}    # terms look like F24, S25: sort by year, then Spring, Summer, Fall


def build_record(*, student: tuple[str, str, str], transcript: list[tuple], enrolled: list[tuple],
                 courses: list[tuple], prereqs: list[tuple], sections: list[tuple],
                 holds: list[str], transfers: list[tuple] = ()) -> dict[str, Any]:
    """student = (id, name, program); transcript = (course, term, grade, grade_points);
    enrolled = (section_id,); courses = (code, title, credits); prereqs = (course, prereq, min_points);
    sections = (section_id, course, schedule, capacity, seats_taken);
    transfers = (course, external_code, equivalency, decided_by): credit, no grade, satisfies prerequisites."""
    sid, name, program = student
    info = {code: (title, int(cr)) for code, title, cr in courses}

    # ---- completed (every attempt) and passed (best attempt per course)
    completed = []
    best: dict[str, float] = {}
    passed: set[str] = set()
    weighted = credits_for_gpa = 0.0
    for course, term, grade, points in sorted(transcript, key=lambda r: (r[1][1:], TERM_ORDER.get(r[1][0], 9), r[0])):
        title, cr = info.get(course, (course, 0))
        completed.append({"course_code": course, "title": title, "credits": cr, "term": term, "grade": grade,
                          "passed": grade not in NOT_PASSED})
        best[course] = max(best.get(course, 0.0), float(points))
        if grade not in NOT_PASSED:
            passed.add(course)
        if grade != "W":
            weighted += float(points) * cr
            credits_for_gpa += cr
    transfer_rows = []
    for course, external, equivalency, decided_by in sorted(transfers):
        title, cr = info.get(course, (course, 0))
        transfer_rows.append({"course_code": course, "title": title, "credits": cr, "external_code": external,
                              "equivalency": float(equivalency), "decided_by": decided_by})
        completed.append({"course_code": course, "title": title, "credits": cr, "term": "Transfer", "grade": "TR",
                          "passed": True})
        best[course] = max(best.get(course, 0.0), 4.0)    # counts as meeting any prerequisite grade
        passed.add(course)                                 # earns credit, not grade points (no GPA effect)
    credits_earned = sum(info.get(c, ("", 0))[1] for c in passed)
    gpa = round(weighted / credits_for_gpa, 2) if credits_for_gpa else None

    # ---- registered now
    by_section = {s[0]: s for s in sections}
    registered = []
    enrolled_courses: set[str] = set()
    for (section_id,) in sorted(enrolled):
        sec = by_section.get(section_id)
        if sec is None:
            continue
        title, cr = info.get(sec[1], (sec[1], 0))
        enrolled_courses.add(sec[1])
        registered.append({"section_id": section_id, "course_code": sec[1], "title": title, "credits": cr,
                           "schedule": sec[2]})
    credits_registered = sum(r["credits"] for r in registered)
    credits_left = max(CREDIT_LIMIT - credits_registered, 0)

    # ---- eligible / not yet eligible
    needs: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for course, prereq, min_points in prereqs:
        needs[course].append((prereq, float(min_points)))
    open_sections: dict[str, list[dict[str, Any]]] = defaultdict(list)
    has_section: set[str] = set()
    for section_id, course, schedule, capacity, taken in sorted(sections):
        has_section.add(course)
        if int(taken) < int(capacity):
            open_sections[course].append({"section_id": section_id, "schedule": schedule,
                                          "seats_left": int(capacity) - int(taken)})

    eligible, blocked = [], []
    for code, (title, cr) in sorted(info.items()):
        if code in passed or code in enrolled_courses or code not in has_section:
            continue
        missing = sorted(p for p, mn in needs.get(code, []) if best.get(p, -1.0) < mn)
        reasons = [f"prereq:{p}" for p in missing]
        if not open_sections.get(code):
            reasons.append("no_open_seat")
        if reasons:
            blocked.append({"course_code": code, "title": title, "credits": cr, "reasons": reasons})
        else:
            eligible.append({"course_code": code, "title": title, "credits": cr,
                             "sections": open_sections[code], "needs_overload": cr > credits_left})

    return {
        "student": {"id": sid, "name": name, "program": program},
        "standing": {"gpa": gpa, "credits_earned": credits_earned, "credits_registered": credits_registered,
                     "credit_limit": CREDIT_LIMIT, "credits_left": credits_left, "holds": sorted(set(holds)),
                     "can_register": not holds},
        "registered": registered,
        "completed": completed,
        "transfers": transfer_rows,
        "eligible": eligible,
        "blocked": blocked,
    }


def load_record(connect, student_id: str) -> dict[str, Any]:
    """Read the caller's rows through RLS and build the page. `connect` is app.db.connect (injectable for tests)."""
    with connect("dispatch_rw", student_id=student_id) as conn:
        me = conn.execute("SELECT student_id, name, program FROM students").fetchone()
        if me is None:
            return {}
        transcript = conn.execute("SELECT course_code, term, grade, grade_points FROM transcript").fetchall()
        enrolled = conn.execute("SELECT section_id FROM enrollments").fetchall()
        holds = [k for (k,) in conn.execute("SELECT kind FROM holds WHERE active").fetchall()]
        transfers = conn.execute(
            "SELECT course_code, external_code, equivalency, decided_by FROM transfer_credits").fetchall()
        courses = conn.execute("SELECT course_code, title, credits FROM courses").fetchall()
        prereqs = conn.execute("SELECT course_code, prereq_code, min_grade_points FROM prerequisites").fetchall()
        sections = conn.execute("SELECT section_id, course_code, schedule, capacity, seats_taken FROM sections").fetchall()
    return build_record(student=tuple(me), transcript=[tuple(r) for r in transcript], enrolled=[tuple(r) for r in enrolled],
                        courses=[tuple(r) for r in courses], prereqs=[tuple(r) for r in prereqs],
                        sections=[tuple(r) for r in sections], holds=holds, transfers=[tuple(r) for r in transfers])
