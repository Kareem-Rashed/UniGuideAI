// Mock data and logic for GET /v1/record (BACKEND_MODE=mock only). Synthetic. Mirrors the rules of
// backend/app/record/service.py on a tiny catalog; the live backend reads the real tables through RLS.
import type { RecordData } from "../api-types";

const COURSES: Record<string, { title: string; credits: number }> = {
  "CSCE-1101": { title: "Introduction to Programming", credits: 3 },
  "CSCE-2301": { title: "Data Structures", credits: 3 },
  "CSCE-3104": { title: "Operating Systems", credits: 3 },
  "CSCE-3401": { title: "Algorithms", credits: 3 },
  "CSCE-4502": { title: "Computer Security", credits: 3 },
  "CSCE-4801": { title: "Machine Learning", credits: 3 },
  "ENGL-1101": { title: "Academic Writing", credits: 3 },
  "MATH-1101": { title: "Calculus I", credits: 3 },
  "MATH-2301": { title: "Linear Algebra", credits: 3 },
};
const PREREQS: [string, string][] = [
  ["CSCE-2301", "CSCE-1101"], ["CSCE-3104", "CSCE-2301"], ["CSCE-3401", "CSCE-2301"],
  ["CSCE-4502", "CSCE-3401"], ["CSCE-4801", "CSCE-3401"], ["CSCE-4801", "MATH-2301"],
];
const MIN_POINTS = 2.0;                       // grade C, like the database default
const CREDIT_LIMIT = 18;

type T = [course: string, term: string, grade: string, points: number];
const TRANSCRIPTS: Record<string, T[]> = {
  malek: [["CSCE-1101", "F24", "B+", 3.3], ["MATH-1101", "F24", "A-", 3.7], ["ENGL-1101", "F24", "A", 4.0],
    ["CSCE-2301", "S25", "B", 3.0]],
  nour: [["CSCE-1101", "F24", "A", 4.0], ["MATH-1101", "F24", "B", 3.0], ["ENGL-1101", "F24", "B+", 3.3],
    ["CSCE-2301", "S25", "A-", 3.7], ["CSCE-3401", "F25", "B+", 3.3]],
};
const PROFILE: Record<string, { id: string; name: string }> = {
  malek: { id: "2026014", name: "Malek Fawzy" },
  nour: { id: "2026002", name: "Nour Adel" },
};
const PROGRAM = "Computer Science and Engineering";
const TERM_ORDER: Record<string, number> = { S: 0, U: 1, F: 2 };
const NOT_PASSED = new Set(["F", "W"]);

export type MockSection = { course: string; capacity: number; taken: number; schedule: string };

export function mockRecord(user: string, sections: Record<string, MockSection>, enrolled: Set<string>): RecordData | null {
  const who = PROFILE[user];
  if (!who) return null;
  const tr = [...(TRANSCRIPTS[user] ?? [])].sort((a, b) =>
    a[1].slice(1).localeCompare(b[1].slice(1)) || (TERM_ORDER[a[1][0]] ?? 9) - (TERM_ORDER[b[1][0]] ?? 9));
  const best: Record<string, number> = {};
  const passed = new Set<string>();
  let weighted = 0, gpaCredits = 0;
  for (const [course, , grade, points] of tr) {
    const cr = COURSES[course]?.credits ?? 0;
    best[course] = Math.max(best[course] ?? 0, points);
    if (!NOT_PASSED.has(grade)) passed.add(course);
    if (grade !== "W") { weighted += points * cr; gpaCredits += cr; }
  }
  const registered = [...enrolled].sort().filter((id) => sections[id]).map((id) => {
    const s = sections[id]; const c = COURSES[s.course];
    return { section_id: id, course_code: s.course, title: c?.title ?? s.course, credits: c?.credits ?? 0, schedule: s.schedule };
  });
  const enrolledCourses = new Set(registered.map((r) => r.course_code));
  const credits_registered = registered.reduce((n, r) => n + r.credits, 0);
  const credits_left = Math.max(CREDIT_LIMIT - credits_registered, 0);

  const eligible: RecordData["eligible"] = [];
  const blocked: RecordData["blocked"] = [];
  for (const [code, c] of Object.entries(COURSES).sort(([a], [b]) => a.localeCompare(b))) {
    const secs = Object.entries(sections).filter(([, s]) => s.course === code).sort(([a], [b]) => a.localeCompare(b));
    if (passed.has(code) || enrolledCourses.has(code) || secs.length === 0) continue;
    const reasons = PREREQS.filter(([course, p]) => course === code && (best[p] ?? -1) < MIN_POINTS).map(([, p]) => `prereq:${p}`).sort();
    const open = secs.filter(([, s]) => s.taken < s.capacity)
      .map(([id, s]) => ({ section_id: id, schedule: s.schedule, seats_left: s.capacity - s.taken }));
    if (open.length === 0) reasons.push("no_open_seat");
    if (reasons.length) blocked.push({ course_code: code, title: c.title, credits: c.credits, reasons });
    else eligible.push({ course_code: code, title: c.title, credits: c.credits, sections: open, needs_overload: c.credits > credits_left });
  }
  return {
    student: { id: who.id, name: who.name, program: PROGRAM },
    standing: {
      gpa: gpaCredits ? Math.round((weighted / gpaCredits) * 100) / 100 : null,
      credits_earned: [...passed].reduce((n, c) => n + (COURSES[c]?.credits ?? 0), 0),
      credits_registered, credit_limit: CREDIT_LIMIT, credits_left, holds: [], can_register: true,
    },
    registered,
    completed: tr.map(([course, term, grade]) => ({
      course_code: course, title: COURSES[course]?.title ?? course, credits: COURSES[course]?.credits ?? 0,
      term, grade, passed: !NOT_PASSED.has(grade),
    })),
    eligible, blocked,
  };
}
