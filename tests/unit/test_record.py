"""record/: the student status page (standing, registered, completed, eligible, blocked). Pure function, no database."""

from __future__ import annotations

from app.record.service import CREDIT_LIMIT, build_record

COURSES = [("CSCE-1101", "Intro", 3), ("CSCE-2301", "Data Structures", 3), ("CSCE-3401", "Algorithms", 3),
           ("CSCE-4502", "Security", 3), ("MATH-2301", "Linear Algebra", 3), ("ENGL-1101", "Writing", 3),
           ("CSCE-5000", "Capstone", 6)]
PREREQS = [("CSCE-2301", "CSCE-1101", 2.0), ("CSCE-3401", "CSCE-2301", 2.0), ("CSCE-4502", "CSCE-3401", 2.0),
           ("CSCE-5000", "CSCE-4502", 2.0)]
SECTIONS = [("CSCE-1101-01", "CSCE-1101", "Sun 08:00", 30, 5), ("CSCE-2301-01", "CSCE-2301", "Sun/Tue 10:00", 30, 10), ("CSCE-3401-01", "CSCE-3401", "Mon 12:00", 30, 12),
            ("CSCE-4502-01", "CSCE-4502", "Wed 12:00", 25, 25), ("MATH-2301-02", "MATH-2301", "Sun 14:00", 40, 31),
            ("ENGL-1101-01", "ENGL-1101", "Tue 09:00", 20, 3), ("CSCE-5000-01", "CSCE-5000", "Thu 09:00", 10, 1)]
STUDENT = ("2026014", "Malek Fawzy", "Computer Science and Engineering")


def record(**kw):
    base = dict(student=STUDENT, transcript=[], enrolled=[], courses=COURSES, prereqs=PREREQS, sections=SECTIONS, holds=[])
    base.update(kw)
    return build_record(**base)


def codes(items):
    return [i["course_code"] for i in items]


def test_new_student_is_eligible_only_for_courses_without_unmet_prerequisites():
    r = record()
    assert codes(r["eligible"]) == ["CSCE-1101", "ENGL-1101", "MATH-2301"]
    assert {b["course_code"] for b in r["blocked"]} == {"CSCE-2301", "CSCE-3401", "CSCE-4502", "CSCE-5000"}
    assert r["standing"]["gpa"] is None and r["standing"]["credits_earned"] == 0 and r["standing"]["can_register"]


def test_passing_a_prerequisite_unlocks_the_next_course():
    r = record(transcript=[("CSCE-1101", "F24", "B", 3.0)])
    assert "CSCE-2301" in codes(r["eligible"])
    assert "CSCE-1101" not in codes(r["eligible"]) and "CSCE-1101" in codes(r["completed"])
    assert r["standing"]["credits_earned"] == 3 and r["standing"]["gpa"] == 3.0


def test_a_grade_below_the_minimum_does_not_meet_the_prerequisite():
    r = record(transcript=[("CSCE-1101", "F24", "D+", 1.3)])
    blocked = {b["course_code"]: b["reasons"] for b in r["blocked"]}
    assert blocked["CSCE-2301"] == ["prereq:CSCE-1101"] and "CSCE-2301" not in codes(r["eligible"])


def test_a_failed_attempt_can_be_retaken_and_a_later_pass_counts_once():
    r = record(transcript=[("CSCE-1101", "F24", "F", 0.0), ("CSCE-1101", "S25", "B", 3.0)])
    assert r["standing"]["credits_earned"] == 3                      # one pass, counted once
    assert r["standing"]["gpa"] == 1.5                               # (0*3 + 3*3) / 6: every graded attempt counts
    assert "CSCE-2301" in codes(r["eligible"])
    failed_only = record(transcript=[("CSCE-1101", "F24", "F", 0.0)])
    assert "CSCE-1101" in codes(failed_only["eligible"])             # may retake


def test_withdrawals_earn_no_credit_and_do_not_affect_gpa():
    r = record(transcript=[("CSCE-1101", "F24", "W", 0.0), ("ENGL-1101", "F24", "A", 4.0)])
    assert r["standing"]["credits_earned"] == 3 and r["standing"]["gpa"] == 4.0
    assert "CSCE-1101" in codes(r["eligible"])


def test_registered_courses_are_listed_and_not_offered_again():
    r = record(transcript=[("CSCE-1101", "F24", "A", 4.0)], enrolled=[("CSCE-2301-01",)])
    assert [x["section_id"] for x in r["registered"]] == ["CSCE-2301-01"]
    assert "CSCE-2301" not in codes(r["eligible"]) and "CSCE-2301" not in codes(r["blocked"])
    assert r["standing"]["credits_registered"] == 3 and r["standing"]["credits_left"] == CREDIT_LIMIT - 3


def test_a_full_section_is_blocked_with_the_seat_reason_even_when_prerequisites_are_met():
    r = record(transcript=[("CSCE-1101", "F24", "A", 4.0), ("CSCE-2301", "S25", "A", 4.0), ("CSCE-3401", "F25", "B", 3.0)])
    blocked = {b["course_code"]: b["reasons"] for b in r["blocked"]}
    assert blocked["CSCE-4502"] == ["no_open_seat"]


def test_holds_are_reported_and_registration_is_flagged_closed():
    r = record(holds=["financial", "financial", "advising"])
    assert r["standing"]["holds"] == ["advising", "financial"] and r["standing"]["can_register"] is False


def test_a_course_over_the_remaining_credit_limit_is_flagged_as_needing_an_overload_petition():
    passed = [("CSCE-4502", "S26", "A", 4.0)]
    light = record(transcript=passed, enrolled=[("ENGL-1101-01",)])                   # 3 registered, 15 left
    assert [e for e in light["eligible"] if e["course_code"] == "CSCE-5000"][0]["needs_overload"] is False
    five = [("ENGL-1101-01",), ("MATH-2301-02",), ("CSCE-1101-01",), ("CSCE-2301-01",), ("CSCE-3401-01",)]
    heavy = record(transcript=passed, enrolled=five)                                  # 15 registered, 3 left
    assert heavy["standing"]["credits_registered"] == 15 and heavy["standing"]["credits_left"] == 3
    assert [e for e in heavy["eligible"] if e["course_code"] == "CSCE-5000"][0]["needs_overload"] is True


def test_completed_courses_are_listed_oldest_term_first_with_titles_and_credits():
    r = record(transcript=[("CSCE-2301", "S25", "A-", 3.7), ("CSCE-1101", "F24", "B", 3.0), ("ENGL-1101", "F25", "A", 4.0)])
    assert [(c["course_code"], c["term"]) for c in r["completed"]] == [("CSCE-1101", "F24"), ("CSCE-2301", "S25"),
                                                                       ("ENGL-1101", "F25")]
    assert r["completed"][0]["title"] == "Intro" and r["completed"][0]["credits"] == 3
    assert r["standing"]["gpa"] == round((3.0 * 3 + 3.7 * 3 + 4.0 * 3) / 9, 2)


def test_the_record_names_only_the_given_student():
    r = record()
    assert r["student"] == {"id": "2026014", "name": "Malek Fawzy", "program": "Computer Science and Engineering"}


def test_transfer_credit_counts_as_completed_and_unlocks_prerequisites_without_touching_gpa():
    r = record(transcript=[("CSCE-1101", "F24", "B", 3.0), ("CSCE-2301", "S25", "B", 3.0)],
               transfers=[("CSCE-3401", "SEC 201", 0.714, "policy")])
    assert r["transfers"] == [{"course_code": "CSCE-3401", "title": "Algorithms", "credits": 3, "external_code": "SEC 201",
                               "equivalency": 0.714, "decided_by": "policy"}]
    tr = [c for c in r["completed"] if c["grade"] == "TR"]
    assert tr == [{"course_code": "CSCE-3401", "title": "Algorithms", "credits": 3, "term": "Transfer", "grade": "TR",
                   "passed": True}]
    assert r["standing"]["credits_earned"] == 9 and r["standing"]["gpa"] == 3.0       # credit yes, grade points no
    assert "CSCE-3401" not in codes(r["eligible"]) + codes(r["blocked"])               # nothing to take again
    blocked = {b["course_code"]: b["reasons"] for b in r["blocked"]}
    assert blocked["CSCE-4502"] == ["no_open_seat"]                                    # prerequisite met by transfer
