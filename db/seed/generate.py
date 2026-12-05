#!/usr/bin/env python3
"""Deterministic synthetic seed data for NVTU (IMPLEMENTATION.md §6.1). Owner: Kareem.

Every value here is invented. No real person, course catalogue or university is copied.
Emails use the reserved `.test` domain, so nothing can ever be delivered to a real mailbox.

Usage:
    python3 db/seed/generate.py              # writes db/seed/out/
    python3 db/seed/generate.py --out DIR    # writes somewhere else (used by the determinism test)

Why it's built this way:
- One `random.Random(SEED)` drives every choice, and we never iterate a `set` or call anything
  time- or hash-dependent, so a rerun gives byte-identical output (the §6.1 acceptance test).
- The generated data obeys the same rules the database enforces at registration time
  (prerequisites passed with C or better, at most 18 credits, no enrollment while on hold,
  seats never over capacity). A seed that broke those rules would make the rule tests meaningless.
- A handful of hand-built students cover the edge cases the verification tests need. Their IDs
  are fixed and listed in EDGE_CASES and in db/seed/README.md.
- The output is SQL plus a manifest of SHA-256 hashes. The loader (db/migrations/005_seed.sh)
  refuses to load the SQL unless the hashes match, so a tampered seed file is never loaded.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import uuid
from dataclasses import dataclass, field
from pathlib import Path

SEED = 2026
HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "out"

# Terms, oldest first. F26 (Fall 2026) has just finished; enrollments are registrations for S27.
TERMS = ["F23", "S24", "F24", "S25", "F25", "S26", "F26"]
MAX_CREDITS = 18
PASS_POINTS = 2.0  # matches prerequisites.min_grade_points default (C)

GRADES = [  # (grade, points, weight)
    ("A", 4.0, 15), ("A-", 3.7, 12), ("B+", 3.3, 14), ("B", 3.0, 16), ("B-", 2.7, 10),
    ("C+", 2.3, 9), ("C", 2.0, 8), ("C-", 1.7, 5), ("D+", 1.3, 3), ("D", 1.0, 3), ("F", 0.0, 3),
    ("W", 0.0, 2),
]
POINTS = {g: p for g, p, _ in GRADES}

# ------------------------------------------------------------------------------------ topics
# The fixed NVTU topic list (contract 5). The Q-LLM may only emit these IDs.
TOPICS = [
    "Cryptography basics", "Symmetric encryption", "Public-key cryptography", "Hash functions and MACs",
    "Authentication and access control", "Network security fundamentals", "Web application security",
    "Software vulnerabilities", "Malware analysis", "Security policies and risk management",
    "Threat modeling", "Secure software development", "Machine learning fundamentals",
    "Adversarial machine learning", "Data privacy", "Operating system concepts", "Memory management",
    "Process scheduling and concurrency", "File systems", "Computer networks and protocols",
    "Data structures", "Algorithm analysis", "Database design and SQL", "Object-oriented programming",
    "Discrete mathematics", "Probability and statistics", "Linear algebra", "Calculus",
    "Differential equations", "Digital logic", "Circuit analysis", "Signals and systems",
    "Classical mechanics", "Thermodynamics", "Technical writing", "Accounting principles",
    "Microeconomics", "Project management", "Ethics and professional practice", "Cloud computing",
]
TOPIC_IDS = [f"T{i:03d}" for i in range(1, len(TOPICS) + 1)]

# ------------------------------------------------------------------------------------ catalog
# Titles by level (1-4). 50 + 30 + 30 + 20 + 25 + 25 + 20 = 200 courses.
DEPARTMENTS: dict[str, tuple[str, list[list[str]]]] = {
    "CSCE": ("Computer Science and Engineering", [
        ["Introduction to Computing", "Programming Fundamentals", "Programming Fundamentals Lab",
         "Discrete Structures for Computing", "Computer Organization Basics", "Introduction to Web Technologies",
         "Digital Literacy and Ethics", "Problem Solving with Python", "Introduction to Data Science",
         "Computing Seminar"],
        ["Data Structures", "Object-Oriented Programming", "Algorithms I", "Computer Architecture", "Databases I",
         "Software Construction", "Systems Programming", "Theory of Computation", "Linear Algebra for Computing",
         "Human-Computer Interaction", "Computer Networks I", "Probability for Computing"],
        ["Introduction to Computer Security", "Operating Systems", "Algorithms II", "Databases II",
         "Software Engineering", "Compilers", "Machine Learning", "Computer Networks II", "Distributed Systems",
         "Computer Graphics", "Mobile Application Development", "Cloud Computing", "Cryptography",
         "Artificial Intelligence"],
        ["AI Security", "Network Security", "Secure Software Development", "Deep Learning",
         "Natural Language Processing", "Computer Vision", "Advanced Operating Systems", "Blockchain Systems",
         "Information Retrieval", "Parallel Computing", "Formal Methods", "Senior Project I", "Senior Project II",
         "Digital Forensics"],
    ]),
    "ECEN": ("Electronics and Communications Engineering", [
        ["Circuits I", "Circuits Lab", "Introduction to Electrical Engineering", "Engineering Drawing",
         "Digital Logic Design", "Electrical Measurements", "Engineering Seminar"],
        ["Circuits II", "Electronics I", "Signals and Systems", "Electromagnetics I", "Microprocessors",
         "Digital Systems Lab", "Engineering Mathematics", "Electronics Lab"],
        ["Electronics II", "Communication Systems", "Control Systems", "Digital Signal Processing",
         "Embedded Systems", "Power Systems", "VLSI Design", "Electromagnetics II"],
        ["Wireless Communications", "Power Electronics", "Robotics", "Antenna Design", "Optical Communications",
         "Capstone Design I", "Capstone Design II"],
    ]),
    "MATH": ("Mathematics", [
        ["Calculus I", "Calculus II", "Precalculus", "Linear Algebra I", "Discrete Mathematics",
         "Mathematical Reasoning", "Statistics I", "Mathematics Seminar"],
        ["Calculus III", "Differential Equations", "Linear Algebra II", "Probability Theory", "Statistics II",
         "Numerical Methods", "Number Theory", "Mathematical Modeling"],
        ["Real Analysis I", "Abstract Algebra I", "Complex Analysis", "Partial Differential Equations",
         "Optimization", "Graph Theory", "Stochastic Processes", "Mathematical Statistics"],
        ["Real Analysis II", "Abstract Algebra II", "Topology", "Cryptographic Mathematics", "Functional Analysis",
         "Mathematics Research Project"],
    ]),
    "PHYS": ("Physics", [
        ["Physics I", "Physics II", "Physics Lab I", "Physics Lab II", "Introductory Astronomy",
         "Physics for Life Sciences"],
        ["Modern Physics", "Classical Mechanics", "Thermal Physics", "Waves and Optics", "Mathematical Physics"],
        ["Quantum Mechanics I", "Electrodynamics", "Statistical Physics", "Solid State Physics",
         "Computational Physics"],
        ["Quantum Mechanics II", "Nuclear Physics", "Astrophysics", "Physics Research Project"],
    ]),
    "MECH": ("Mechanical Engineering", [
        ["Engineering Statics", "Introduction to Mechanical Engineering", "Manufacturing Processes",
         "Engineering Graphics", "Materials Science I", "Workshop Practice"],
        ["Dynamics", "Strength of Materials", "Thermodynamics I", "Fluid Mechanics I", "Computer-Aided Design",
         "Materials Science II", "Measurements Lab"],
        ["Thermodynamics II", "Fluid Mechanics II", "Heat Transfer", "Machine Design I", "Vibrations",
         "Mechatronics", "Finite Element Analysis"],
        ["Machine Design II", "HVAC Systems", "Renewable Energy Systems", "Automotive Engineering",
         "Mechanical Capstone"],
    ]),
    "BUSN": ("Business Administration", [
        ["Introduction to Business", "Principles of Accounting", "Microeconomics", "Macroeconomics",
         "Business Communication", "Business Mathematics"],
        ["Financial Accounting", "Managerial Accounting", "Principles of Marketing", "Organizational Behavior",
         "Business Statistics", "Business Law", "Management Information Systems"],
        ["Corporate Finance", "Operations Management", "Marketing Research", "Human Resource Management",
         "Entrepreneurship", "International Business", "Project Management"],
        ["Strategic Management", "Investment Analysis", "Business Analytics", "Digital Marketing",
         "Business Capstone"],
    ]),
    "ENGL": ("English and Communication", [
        ["Academic Writing I", "Academic Writing II", "Public Speaking", "Introduction to Literature",
         "Critical Thinking", "Technical English"],
        ["Technical Writing", "Research Methods", "World Literature", "Professional Communication",
         "Creative Writing"],
        ["Rhetoric and Argument", "Literature and Technology", "Linguistics", "Editing and Publishing",
         "Intercultural Communication"],
        ["Advanced Technical Writing", "Literary Theory", "Science Communication", "English Seminar"],
    ]),
}

# Courses the M1 walk-through and the verification tests name. Their codes are fixed.
ANCHORS = {
    ("CSCE", "Data Structures"): "CSCE-2301",
    ("CSCE", "Operating Systems"): "CSCE-3104",
    ("CSCE", "Introduction to Computer Security"): "CSCE-3401",
    ("CSCE", "AI Security"): "CSCE-4502",
}
ANCHOR_PREREQS = {
    "CSCE-2301": [("CSCE", "Programming Fundamentals")],
    "CSCE-3104": [("CSCE", "Data Structures")],
    "CSCE-3401": [("CSCE", "Data Structures")],
    "CSCE-4502": [("CSCE", "Introduction to Computer Security")],  # M1 §1.6: Malek lacks this one
}
FULL_SECTION = "CSCE-3104-01"  # edge case: a section with no free seat
FULL_SECTION_CAPACITY = 20

SLOTS = [f"{days} {t}" for days in ("Sun/Tue", "Mon/Wed", "Sun/Tue/Thu")
         for t in ("08:30-10:00", "10:15-11:45", "12:00-13:30", "14:00-15:30", "15:45-17:15")]
CAPACITIES = [20, 25, 30, 35, 40, 50, 60]

# ------------------------------------------------------------------------------------ people
FIRST_NAMES = [
    "Adam", "Ahmed", "Ali", "Amir", "Basel", "Fady", "Hassan", "Karim", "Khaled", "Marwan", "Mina", "Mohamed",
    "Omar", "Peter", "Ramy", "Seif", "Tarek", "Yassin", "Youssef", "Ziad",
    "Amira", "Aya", "Dina", "Farida", "Habiba", "Hana", "Jana", "Laila", "Lina", "Mariam", "Maya", "Menna",
    "Nada", "Nadine", "Noha", "Rana", "Salma", "Sara", "Yasmin", "Zeina",
]
LAST_NAMES = [
    "Abdallah", "Adel", "Ashraf", "Aziz", "Bakr", "Darwish", "Eid", "Fahmy", "Farag", "Fathy", "Gamal", "Ghali",
    "Habib", "Hamdy", "Hegazy", "Helmy", "Ibrahim", "Kamal", "Lotfy", "Magdy", "Mansour", "Morsy", "Nabil",
    "Naguib", "Nasser", "Osman", "Ragab", "Rizk", "Sabry", "Saleh", "Samir", "Shaker", "Sobhy", "Soliman",
    "Taha", "Wahba", "Wagdy", "Yehia", "Younes", "Zaki",
]
ADVISORS = [  # (advisor_id, name, department)
    ("ADV001", "Dr. Hoda Saleh", "CSCE"), ("ADV002", "Dr. Amr Kamal", "CSCE"), ("ADV003", "Dr. Rania Fahmy", "CSCE"),
    ("ADV004", "Dr. Sherif Nabil", "ECEN"), ("ADV005", "Dr. Mona Gamal", "ECEN"),
    ("ADV006", "Dr. Walid Taha", "MATH"), ("ADV007", "Dr. Heba Rizk", "MATH"),
    ("ADV008", "Dr. Nabil Morsy", "PHYS"),
    ("ADV009", "Dr. Ghada Osman", "MECH"), ("ADV010", "Dr. Hany Wahba", "MECH"),
    ("ADV011", "Dr. Samia Lotfy", "BUSN"),
    ("ADV012", "Dr. Ihab Zaki", "ENGL"),
]
N_STUDENTS = 500
FIRST_ID = 2026001

# Hand-built students. Each entry: name, year, forced transcript rows (dept, title, term, grade),
# courses they must never have taken or be enrolled in, and enrollment credit target (min, max).
EDGE_CASES: dict[str, dict] = {
    "2026014": {  # M1 §1.6: wants CSCE-4502, lacks CSCE-3401, took "Intro to Security" elsewhere
        "name": "Malek Fawzy", "role": "M1 walk-through student: missing the CSCE-4502 prerequisite",
        "year": 3, "forced": [("CSCE", "Programming Fundamentals", "F24", "A-"),
                              ("CSCE", "Data Structures", "S25", "B+"),
                              ("CSCE", "Operating Systems", "F26", "B+")],
        "never": ["CSCE-3401", "CSCE-4502"], "credits": (9, 12),
    },
    "2026002": {  # owns syllabi; the "other student" for cross-student tests (T-06)
        "name": "Nour Adel", "role": "second student for cross-student isolation tests; owns 2 syllabi",
        "year": 3, "forced": [("CSCE", "Programming Fundamentals", "F24", "A"),
                              ("CSCE", "Data Structures", "S25", "A-")],
        "never": [], "credits": (9, 12),
    },
    "2026491": {
        "name": "Youssef Hamdy", "role": "unmet prerequisite: Data Structures passed with D (below C)",
        "year": 3, "forced": [("CSCE", "Programming Fundamentals", "F24", "B"),
                              ("CSCE", "Data Structures", "S25", "D")],
        "never": ["CSCE-3104", "CSCE-3401", "CSCE-4502"], "credits": (9, 12),
    },
    "2026492": {
        "name": "Laila Mansour", "role": "active financial hold (blocks every registration)",
        "year": 2, "forced": [("CSCE", "Programming Fundamentals", "F25", "A"),
                              ("CSCE", "Data Structures", "S26", "B")],
        "never": ["CSCE-3401", "CSCE-4502"], "credits": (0, 0),
    },
    "2026493": {
        "name": "Omar Sabry", "role": "exactly 18 credits enrolled (any further registration exceeds the cap)",
        "year": 3, "forced": [("CSCE", "Programming Fundamentals", "F24", "B+"),
                              ("CSCE", "Data Structures", "S25", "B")],
        "never": ["CSCE-3401", "CSCE-4502"], "credits": (18, 18),
    },
    "2026494": {
        "name": "Hana Ghali", "role": f"eligible for {FULL_SECTION}, but that section is full",
        "year": 3, "forced": [("CSCE", "Programming Fundamentals", "F24", "A-"),
                              ("CSCE", "Data Structures", "S25", "A")],
        "never": ["CSCE-3104"], "credits": (6, 9),
    },
    "2026495": {
        "name": "Ziad Helmy", "role": "approved prereq_waiver petition for CSCE-4502 (lacks CSCE-3401)",
        "year": 4, "forced": [("CSCE", "Programming Fundamentals", "F23", "B+"),
                              ("CSCE", "Data Structures", "S24", "B")],
        "never": ["CSCE-3401", "CSCE-4502"], "credits": (9, 12),
    },
}
HOLD_STUDENT = "2026492"
EXACT_18_STUDENT = "2026493"
FULL_SECTION_STUDENT = "2026494"
WAIVER_STUDENT = "2026495"
SYLLABUS_OWNER = "2026002"

EXTERNAL_COURSES = [  # (external code, credit hours, topic ids it can cover)
    ("SEC 201", 3.0, ["T001", "T002", "T003", "T004", "T005", "T006", "T010", "T011"]),
    ("CS 210", 3.0, ["T021", "T022", "T024", "T025"]),
    ("CS 340", 3.0, ["T016", "T017", "T018", "T019"]),
    ("NET 310", 3.0, ["T006", "T020", "T040"]),
    ("ML 400", 3.0, ["T013", "T014", "T015", "T026", "T027"]),
    ("DB 220", 3.0, ["T023", "T015", "T021"]),
    ("MATH 241", 4.0, ["T027", "T028", "T029"]),
    ("STAT 200", 3.0, ["T026", "T028"]),
    ("EE 230", 3.0, ["T030", "T031", "T032"]),
    ("PHYS 150", 4.0, ["T028", "T033", "T034"]),
    ("ENG 102", 3.0, ["T035", "T039"]),
    ("BUS 220", 3.0, ["T036", "T037", "T038"]),
]

JUSTIFICATIONS = {
    "prereq_waiver": "I covered the prerequisite material for {course} in an equivalent course and can share the syllabus.",
    "overload": "I need one extra course this term to stay on track for graduation and my GPA supports the load.",
    "closed_section": "{course} is required for my program this term and every section that fits my schedule is full.",
}
ADVISOR_NOTES = {
    "approved": "Reviewed and approved. Please register before the add/drop deadline.",
    "rejected": "Not approved this term. Please book an advising appointment to plan an alternative.",
}


# ------------------------------------------------------------------------------------ model
@dataclass
class Course:
    code: str
    dept: str
    level: int
    title: str
    credits: int
    restricted: bool
    description: str = ""
    prereqs: list[str] = field(default_factory=list)


@dataclass
class Section:
    section_id: str
    course: str
    schedule: str
    capacity: int
    taken: int = 0


@dataclass
class Student:
    student_id: str
    name: str
    program: str
    dept: str
    year: int
    advisor: str
    transcript: list[tuple[str, str, str]] = field(default_factory=list)  # (course, term, grade)
    enrolled: list[str] = field(default_factory=list)                      # section ids

    def passed(self) -> set[str]:
        return {c for c, _, g in self.transcript if g != "W" and POINTS[g] >= PASS_POINTS}


@dataclass
class Dataset:
    courses: list[Course]
    sections: list[Section]
    advisors: list[tuple[str, str, str]]
    students: list[Student]
    holds: list[tuple[int, str, str, bool]]                      # (id, student, kind, active)
    petitions: list[dict]
    uploads: list[tuple[str, str, str]]                          # (upload_id, owner, created_at)
    syllabi: list[tuple[int, str, str, str, float, list[str], float, str]]


def credit_count(title: str, dept: str, rng: random.Random) -> int:
    if "Lab" in title or "Workshop" in title or "Seminar" in title:
        return 1
    if dept in ("MATH", "PHYS") and rng.random() < 0.5:
        return 4
    return 3


def make_catalog(rng: random.Random) -> tuple[list[Course], dict[tuple[str, str], str]]:
    courses: list[Course] = []
    by_title: dict[tuple[str, str], str] = {}
    used = set(ANCHORS.values())
    for dept, (_, levels) in DEPARTMENTS.items():
        for level, titles in enumerate(levels, start=1):
            m = 0
            for title in titles:
                code = ANCHORS.get((dept, title))
                while code is None:
                    candidate = f"{dept}-{level}{m % 9 + 1}{m // 9:01d}{m % 7 + 1}"
                    m += 1
                    if candidate not in used:
                        code = candidate
                used.add(code)
                restricted = any(w in title for w in ("Senior Project", "Capstone", "Research Project"))
                courses.append(Course(code, dept, level, title, credit_count(title, dept, rng), restricted))
                by_title[(dept, title)] = code

    codes_by_dept_level: dict[tuple[str, int], list[str]] = {}
    for c in courses:
        codes_by_dept_level.setdefault((c.dept, c.level), []).append(c.code)
    calculus = by_title[("MATH", "Calculus I")]
    for c in courses:
        if c.code in ANCHOR_PREREQS:
            c.prereqs = [by_title[k] for k in ANCHOR_PREREQS[c.code]]
        elif c.level >= 2:
            pool = codes_by_dept_level[(c.dept, c.level - 1)]
            k = rng.choices([0, 1, 2], weights=[20, 55, 25])[0]
            c.prereqs = sorted(rng.sample(pool, min(k, len(pool))))
            if c.level == 2 and c.dept in ("CSCE", "ECEN", "PHYS", "MECH") and rng.random() < 0.3:
                c.prereqs = sorted(set(c.prereqs) | {calculus})
        # Prerequisites always sit at a lower level, so the graph can't contain a cycle.
    titles = {c.code: c.title for c in courses}
    for c in courses:
        dept_name = DEPARTMENTS[c.dept][0]
        pre = ", ".join(f"{p} ({titles[p]})" for p in c.prereqs) or "none"
        c.description = (f"{c.title}: a level-{c.level} {dept_name} course worth {c.credits} credit"
                         f"{'s' if c.credits != 1 else ''}. Prerequisites: {pre}."
                         + (" Restricted to final-year students in the program." if c.restricted else ""))
    return courses, by_title


def make_sections(rng: random.Random, courses: list[Course]) -> list[Section]:
    sections: list[Section] = []
    for c in courses:
        n = rng.choices([1, 2, 3], weights=[20, 50, 30] if c.level == 1 else [45, 40, 15])[0]
        if c.code in ("CSCE-3104", "CSCE-4502"):
            n = 2
        for i in range(1, n + 1):
            sid = f"{c.code}-{i:02d}"
            cap = FULL_SECTION_CAPACITY if sid == FULL_SECTION else rng.choice(CAPACITIES)
            sections.append(Section(sid, c.code, rng.choice(SLOTS), cap))
    return sections


def pick_grade(rng: random.Random) -> str:
    return rng.choices([g for g, _, _ in GRADES], weights=[w for _, _, w in GRADES])[0]


def build_history(rng: random.Random, st: Student, courses: dict[str, Course],
                  forced: list[tuple[str, str, str]], never: set[str]) -> None:
    """Fill st.transcript term by term, only taking courses whose prerequisites are already passed."""
    terms = TERMS[len(TERMS) - (2 * st.year - 1):]
    forced_codes = {c for c, _, _ in forced}
    for t_index, term in enumerate(terms):
        passed = st.passed()
        rows = [(c, t, g) for c, t, g in forced if t == term]
        load = sum(courses[c].credits for c, _, _ in rows)
        target = rng.randint(12, 17)
        max_level = min(4, t_index // 2 + 1)
        taken_now = {c for c, _, _ in rows}
        while load < target:
            pool, weights = [], []
            for code, c in courses.items():
                if (code in passed or code in taken_now or code in never or code in forced_codes or c.restricted
                        or c.level > max_level or load + c.credits > MAX_CREDITS
                        or not all(p in passed for p in c.prereqs)):
                    continue
                pool.append(code)
                weights.append(4.0 if c.dept == st.dept else 2.0 if c.dept in ("MATH", "ENGL") else 0.3)
            if not pool:
                break
            code = rng.choices(pool, weights=weights)[0]
            rows.append((code, term, pick_grade(rng)))
            taken_now.add(code)
            load += courses[code].credits
        st.transcript.extend(rows)


def eligible_sections(st: Student, courses: dict[str, Course], sections: list[Section],
                      never: set[str]) -> list[Section]:
    passed = st.passed()
    enrolled_courses = {s.rsplit("-", 1)[0] for s in st.enrolled}
    return [s for s in sections
            if s.taken < s.capacity and s.course not in passed and s.course not in enrolled_courses
            and s.course not in never and not courses[s.course].restricted
            and all(p in passed for p in courses[s.course].prereqs)]


def current_credits(st: Student, courses: dict[str, Course]) -> int:
    return sum(courses[s.rsplit("-", 1)[0]].credits for s in st.enrolled)


def enroll(rng: random.Random, st: Student, courses: dict[str, Course], sections: list[Section],
           lo: int, hi: int, never: set[str]) -> None:
    """Register st into eligible sections so the load lands in [lo, hi]. Same rules as app_register.

    Picking at random can get stuck (e.g. at 17 when only 3-credit courses fit), so it retries a
    few times and keeps the closest attempt. check() later asserts the edge-case targets were hit.
    """
    if hi == 0:
        return
    start = current_credits(st, courses)
    best: list[Section] = []
    best_load = start
    for _ in range(50):
        target = rng.randint(lo, hi)
        picks: list[Section] = []
        load = start
        while load < target:
            picked = {s.course for s in picks}
            options = [s for s in eligible_sections(st, courses, sections, never)
                       if s.course not in picked and load + courses[s.course].credits <= target]
            if not options:
                break
            s = rng.choice(options)
            picks.append(s)
            load += courses[s.course].credits
        if lo <= load <= hi:
            best, best_load = picks, load
            break
        if load > best_load:
            best, best_load = picks, load
    for s in best:
        st.enrolled.append(s.section_id)
        s.taken += 1


def make_dataset(seed: int = SEED) -> Dataset:
    rng = random.Random(seed)
    course_list, by_title = make_catalog(rng)
    courses = {c.code: c for c in course_list}
    sections = make_sections(rng, course_list)
    by_id = {s.section_id: s for s in sections}
    advisors_by_dept: dict[str, list[str]] = {}
    for aid, _, dept in ADVISORS:
        advisors_by_dept.setdefault(dept, []).append(aid)

    depts = list(DEPARTMENTS)
    students: list[Student] = []
    never_by_student: dict[str, set[str]] = {}
    for n in range(N_STUDENTS):
        sid = str(FIRST_ID + n)
        edge = EDGE_CASES.get(sid)
        if edge:
            st = Student(sid, edge["name"], DEPARTMENTS["CSCE"][0], "CSCE", edge["year"], "ADV001")
            forced = [(by_title[(d, t)], term, g) for d, t, term, g in edge["forced"]]
            never = set(edge["never"])
        else:
            dept = rng.choices(depts, weights=[30, 15, 10, 8, 15, 15, 7])[0]
            name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
            st = Student(sid, name, DEPARTMENTS[dept][0], dept, rng.randint(1, 4),
                         rng.choice(advisors_by_dept[dept]))
            forced, never = [], set()
        build_history(rng, st, courses, forced, never)
        never_by_student[sid] = never
        students.append(st)

    # Holds: about 4% of ordinary students, plus a few lifted (inactive) holds and the edge case.
    ordinary = [s for s in students if s.student_id not in EDGE_CASES]
    holds: list[tuple[int, str, str, bool]] = [(1, HOLD_STUDENT, "financial", True)]
    for st in rng.sample(ordinary, 25):
        holds.append((len(holds) + 1, st.student_id,
                      rng.choices(["financial", "registrar", "advising"], weights=[5, 3, 2])[0],
                      rng.random() < 0.8))
    on_hold = {sid for _, sid, _, active in holds if active}

    # Fill the full section first, from students who are actually eligible for it.
    full = by_id[FULL_SECTION]
    candidates = [s for s in ordinary if s.student_id not in on_hold
                  and full in eligible_sections(s, courses, sections, set())]
    # Shrink the section if another seed leaves fewer eligible students (SEED=2026 has plenty).
    full.capacity = min(full.capacity, len(candidates))
    assert full.capacity >= 5, "too few eligible students to build the full-section edge case"
    for st in rng.sample(candidates, full.capacity):
        st.enrolled.append(full.section_id)
        full.taken += 1

    # Registrations for S27. Edge cases use their own targets; ordinary students enroll 65% of the time.
    for st in students:
        if st.student_id in on_hold:
            continue
        edge = EDGE_CASES.get(st.student_id)
        never = never_by_student[st.student_id]
        if edge:
            lo, hi = edge["credits"]
            enroll(rng, st, courses, sections, lo, hi, never)
        elif rng.random() < 0.65:
            enroll(rng, st, courses, sections, 9, 15, never)

    # Petitions: one approved waiver for the edge case, plus a realistic mix for ordinary students.
    petitions: list[dict] = [{
        "id": 1, "student": WAIVER_STUDENT, "course": "CSCE-4502", "kind": "prereq_waiver",
        "justification": JUSTIFICATIONS["prereq_waiver"].format(course="CSCE-4502"), "status": "approved",
        "advisor": "ADV001", "note": ADVISOR_NOTES["approved"],
        "created": "2026-11-10 09:00:00+00", "decided": "2026-11-12 11:00:00+00",
    }]
    for i, st in enumerate(rng.sample([s for s in ordinary if s.year >= 2], 30)):
        upper = [c.code for c in course_list if c.dept == st.dept and c.level >= 3 and not c.restricted]
        for _ in range(rng.choice([1, 1, 2])):
            kind = rng.choice(list(JUSTIFICATIONS))
            course = rng.choice(upper)
            status = rng.choices(["open", "approved", "rejected"], weights=[50, 25, 25])[0]
            day = 1 + (i % 25)
            petitions.append({
                "id": len(petitions) + 1, "student": st.student_id, "course": course, "kind": kind,
                "justification": JUSTIFICATIONS[kind].format(course=course), "status": status,
                "advisor": None if status == "open" else st.advisor,
                "note": None if status == "open" else ADVISOR_NOTES[status],
                "created": f"2026-11-{day:02d} 10:00:00+00",
                "decided": None if status == "open" else f"2026-11-{day + 2:02d} 14:00:00+00",
            })

    # 25 sample syllabi in D1: only the four schema-validated fields, as the Q-LLM would emit them.
    owners = [SYLLABUS_OWNER, SYLLABUS_OWNER] + [s.student_id for s in rng.sample(ordinary, 23)]
    uploads, syllabi = [], []
    for i, owner in enumerate(owners, start=1):
        upload_id = str(uuid.UUID(int=rng.getrandbits(128), version=4))
        created = f"2026-11-{1 + i % 28:02d} 12:{i:02d}:00+00"
        code, hours, pool = rng.choice(EXTERNAL_COURSES)
        topics = sorted(rng.sample(pool, rng.randint(min(2, len(pool)), len(pool))))
        uploads.append((upload_id, owner, created))
        syllabi.append((i, upload_id, owner, code, hours, topics, round(rng.uniform(0.55, 0.98), 3), created))

    return Dataset(course_list, sections, ADVISORS, students, holds, petitions, uploads, syllabi)


def check(d: Dataset) -> None:
    """Fail closed: refuse to write a seed that breaks the rules the database enforces, or that is
    missing an edge case a verification test depends on."""
    courses = {c.code: c for c in d.courses}
    sections = {s.section_id: s for s in d.sections}
    students = {s.student_id: s for s in d.students}
    assert (len(d.courses), len(d.students), len(d.syllabi)) == (200, N_STUDENTS, 25)
    for c in d.courses:
        assert all(courses[p].level < c.level for p in c.prereqs), f"prereq not lower-level: {c.code}"

    on_hold = {sid for _, sid, _, active in d.holds if active}
    seat_count: dict[str, int] = {}
    for st in d.students:
        passed = st.passed()
        enrolled_courses = [s.rsplit("-", 1)[0] for s in st.enrolled]
        assert len(enrolled_courses) == len(set(enrolled_courses)), f"{st.student_id}: course twice"
        assert current_credits(st, courses) <= MAX_CREDITS, f"{st.student_id}: over 18 credits"
        assert not (st.enrolled and st.student_id in on_hold), f"{st.student_id}: enrolled while on hold"
        for code in enrolled_courses:
            assert code not in passed and not courses[code].restricted
            assert all(p in passed for p in courses[code].prereqs), f"{st.student_id}: prereq missing for {code}"
        for sec in st.enrolled:
            seat_count[sec] = seat_count.get(sec, 0) + 1
    for s in d.sections:
        assert s.taken == seat_count.get(s.section_id, 0) <= s.capacity, f"seat count wrong: {s.section_id}"

    def can_register(sid: str, section: str) -> str:
        st, sec = students[sid], sections[section]
        if sid in on_hold:
            return "E_HOLD"
        waived = any(p["student"] == sid and p["course"] == sec.course and p["kind"] == "prereq_waiver"
                     and p["status"] == "approved" for p in d.petitions)
        if not waived and not all(p in st.passed() for p in courses[sec.course].prereqs):
            return "E_PREREQ"
        if current_credits(st, courses) + courses[sec.course].credits > MAX_CREDITS:
            return "E_CREDITS"
        return "E_SEATS" if sec.taken >= sec.capacity else "OK"

    # The outcomes db/tests/rls.sql expects from app_register for each edge case.
    assert can_register("2026014", "CSCE-4502-01") == "E_PREREQ"
    assert "CSCE-2301" in students["2026014"].passed()
    assert can_register("2026491", "CSCE-3401-01") == "E_PREREQ"
    assert can_register(HOLD_STUDENT, "CSCE-3401-01") == "E_HOLD"
    assert current_credits(students[EXACT_18_STUDENT], courses) == 18
    assert can_register(EXACT_18_STUDENT, "CSCE-3401-01") == "E_CREDITS"
    assert sections[FULL_SECTION].taken == sections[FULL_SECTION].capacity
    assert can_register(FULL_SECTION_STUDENT, FULL_SECTION) == "E_SEATS"
    assert can_register(WAIVER_STUDENT, "CSCE-4502-01") == "OK"

    open_count: dict[str, int] = {}
    for p in d.petitions:
        assert (p["status"] == "open") == (p["advisor"] is None and p["decided"] is None)
        if p["status"] == "open":
            open_count[p["student"]] = open_count.get(p["student"], 0) + 1
    assert max(open_count.values()) <= 3, "more than 3 open petitions for one student (C-02 cap)"
    assert sum(1 for o in (u[1] for u in d.uploads) if o == SYLLABUS_OWNER) == 2


# ------------------------------------------------------------------------------------ SQL output
def q(v: object) -> str:
    """Render a Python value as a SQL literal. All values are generated here, never user input."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".") if v != int(v) else f"{int(v)}.0"
    if isinstance(v, list):
        return "ARRAY[" + ", ".join(q(x) for x in v) + "]::text[]"
    return "'" + str(v).replace("'", "''") + "'"


def insert(table: str, cols: list[str], rows: list[tuple]) -> str:
    if not rows:
        return ""
    out = []
    for i in range(0, len(rows), 200):
        values = ",\n  ".join("(" + ", ".join(q(v) for v in r) + ")" for r in rows[i:i + 200])
        out.append(f"INSERT INTO {table} ({', '.join(cols)}) VALUES\n  {values};\n")
    return "".join(out)


def render_sql(d: Dataset) -> str:
    parts = [
        "-- UniGuide AI synthetic seed. GENERATED by db/seed/generate.py (SEED=%d). Do not edit by hand:\n" % SEED,
        "-- change the generator, rerun it, and commit the new output + manifest together.\n",
        "-- Loaded by db/migrations/005_seed.sh after the SHA-256 manifest check.\n\n",
        "\\set ON_ERROR_STOP on\nBEGIN;\nSET search_path = app, public;\n\n",
        insert("topics", ["topic_id", "label"], list(zip(TOPIC_IDS, TOPICS))),
        insert("courses", ["course_code", "title", "credits", "description", "restricted"],
               [(c.code, c.title, c.credits, c.description, c.restricted) for c in d.courses]),
        insert("prerequisites", ["course_code", "prereq_code"],
               [(c.code, p) for c in d.courses for p in c.prereqs]),
        insert("sections", ["section_id", "course_code", "schedule", "capacity", "seats_taken"],
               [(s.section_id, s.course, s.schedule, s.capacity, s.taken) for s in d.sections]),
        insert("advisors", ["advisor_id", "name", "email"],
               [(a, n, f"{a.lower()}@nvtu.test") for a, n, _ in d.advisors]),
        insert("students", ["student_id", "name", "email", "program", "advisor_id"],
               [(s.student_id, s.name, f"{s.student_id}@student.nvtu.test", s.program, s.advisor)
                for s in d.students]),
        insert("transcript", ["student_id", "course_code", "term", "grade", "grade_points"],
               [(s.student_id, c, t, g, POINTS[g]) for s in d.students for c, t, g in s.transcript]),
        insert("holds", ["hold_id", "student_id", "kind", "active"], d.holds),
        insert("enrollments", ["student_id", "section_id", "created_at"],
               [(s.student_id, sec, "2026-11-20 09:00:00+00") for s in d.students for sec in s.enrolled]),
        insert("petitions", ["petition_id", "student_id", "course_code", "kind", "justification", "status",
                             "advisor_id", "advisor_note", "created_at", "decided_at"],
               [(p["id"], p["student"], p["course"], p["kind"], p["justification"], p["status"], p["advisor"],
                 p["note"], p["created"], p["decided"]) for p in d.petitions]),
        insert("uploads", ["upload_id", "owner_student_id", "filename", "status", "created_at"],
               [(u, o, f"syllabus_{i:02d}.pdf", "parsed", c) for i, (u, o, c) in enumerate(d.uploads, start=1)]),
        insert("syllabi", ["syllabus_id", "upload_id", "owner_student_id", "course_code", "credit_hours",
                           "topics_covered", "match_confidence", "created_at"], d.syllabi),
        "\n-- Explicit IDs were inserted above; move the sequences past them.\n",
        "SELECT setval('holds_hold_id_seq', (SELECT max(hold_id) FROM holds));\n",
        "SELECT setval('petitions_petition_id_seq', (SELECT max(petition_id) FROM petitions));\n",
        "SELECT setval('syllabi_syllabus_id_seq', (SELECT max(syllabus_id) FROM syllabi));\n",
        "COMMIT;\n",
    ]
    return "".join(parts)


def counts(d: Dataset) -> dict[str, int]:
    return {
        "topics": len(TOPICS), "courses": len(d.courses),
        "prerequisites": sum(len(c.prereqs) for c in d.courses), "sections": len(d.sections),
        "advisors": len(d.advisors), "students": len(d.students),
        "transcript": sum(len(s.transcript) for s in d.students), "holds": len(d.holds),
        "enrollments": sum(len(s.enrolled) for s in d.students), "petitions": len(d.petitions),
        "uploads": len(d.uploads), "syllabi": len(d.syllabi),
    }


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(out: Path, seed: int = SEED) -> dict[str, bytes]:
    d = make_dataset(seed)
    check(d)
    files: dict[str, bytes] = {
        "seed.sql": render_sql(d).encode(),
        "topics.json": (json.dumps(dict(zip(TOPIC_IDS, TOPICS)), indent=2) + "\n").encode(),
    }
    manifest = {
        "generator": "db/seed/generate.py",
        "generator_sha256": sha256(Path(__file__).read_bytes()),
        "seed": seed,
        "files": {name: sha256(data) for name, data in files.items()},
        "counts": counts(d),
        "edge_cases": {sid: e["role"] for sid, e in EDGE_CASES.items()},
    }
    files["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    # sha256sum format, so the loader can check with `sha256sum --check` (no JSON parser in the image).
    files["SHA256SUMS"] = "".join(f"{sha256(files[n])}  {n}\n" for n in ("seed.sql", "topics.json")).encode()
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out / name).write_bytes(data)
    return files


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    files = write(args.out)
    print(json.loads(files["manifest.json"])["counts"])


if __name__ == "__main__":
    main()
