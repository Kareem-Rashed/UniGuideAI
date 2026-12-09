// Mock data and logic for GET /v1/record (BACKEND_MODE=mock only). Synthetic. Mirrors the rules of
// backend/app/record/service.py on a tiny catalog; the live backend reads the real tables through RLS.
import type { RecordData } from "../api-types";

const COURSES: Record<string, { title: string; credits: number }> = {
  "CSCE-1101": { title: "Programming Fundamentals", credits: 3 },
  "CSCE-2301": { title: "Data Structures", credits: 3 },
  "CSCE-3104": { title: "Operating Systems", credits: 3 },
  "CSCE-3401": { title: "Introduction to Computer Security", credits: 3 },
  "CSCE-4502": { title: "AI Security", credits: 3 },
  "CSCE-4801": { title: "Machine Learning", credits: 3 },
  "ENGL-1101": { title: "Academic Writing", credits: 3 },
  "MATH-1101": { title: "Calculus I", credits: 3 },
  "MATH-2301": { title: "Linear Algebra", credits: 3 },
};
const PREREQS: [string, string][] = [
  ["CSCE-2301", "CSCE-1101"], ["CSCE-3104", "CSCE-2301"], ["CSCE-3401", "CSCE-2301"],
  ["CSCE-4502", "CSCE-3401"], ["CSCE-4801", "CSCE-3401"], ["CSCE-4801", "MATH-2301"],
];
// Same fixed topic list and the same course -> topic mapping as db/migrations/008_transfer.sql.
export const TOPIC_LABELS: Record<string, string> = Object.fromEntries([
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
].map((label, i) => [`T${String(i + 1).padStart(3, "0")}`, label]));
const COURSE_TOPICS: Record<string, string[]> = {
  "CSCE-1101": ["T021", "T024"],
  "CSCE-2301": ["T021", "T022", "T024"],
  "CSCE-3104": ["T016", "T017", "T018", "T019"],
  "CSCE-3401": ["T001", "T002", "T003", "T004", "T005", "T006", "T010"],
  "CSCE-4502": ["T008", "T011", "T013", "T014", "T015"],
  "CSCE-4801": ["T013", "T022", "T026", "T027"],
  "ENGL-1101": ["T035"],
  "MATH-1101": ["T028"],
  "MATH-2301": ["T027"],
};
export const TRANSFER_THRESHOLD = 0.7;

export type MockTransfer = { course_code: string; external_code: string; equivalency: number; decided_by: string };
export type Extraction = { course_code: string; credit_hours: number; topics_covered: string[]; match_confidence: number };

export function equivalency(topics: string[], course: string): number {
  const want = COURSE_TOPICS[course] ?? [];
  if (!want.length) return 0;
  return Math.round((want.filter((t) => topics.includes(t)).length / want.length) * 1000) / 1000;
}

/** Mock of topic_focus (010): share of the syllabus's (distinct) topics that belong to the NVTU course. */
export function focus(topics: string[], course: string): number {
  const own = [...new Set(topics)];
  if (!own.length) return 0;
  const want = COURSE_TOPICS[course] ?? [];
  return Math.round((own.filter((t) => want.includes(t)).length / own.length) * 1000) / 1000;
}

/** Mock of app_suggest_transfer (009, 010): up to 3 courses sharing topics, not already passed or credited. */
export function suggestTransfer(user: string, ext: Extraction, transfers: MockTransfer[]) {
  const passed = new Set((TRANSCRIPTS[user] ?? []).filter(([, , g]) => !NOT_PASSED.has(g)).map(([c]) => c));
  return Object.entries(COURSES)
    .filter(([code]) => (COURSE_TOPICS[code] ?? []).some((t) => ext.topics_covered.includes(t)))
    .filter(([code]) => !passed.has(code) && !transfers.some((t) => t.course_code === code))
    .map(([code, c]) => ({ course_code: code, title: c.title, credits: c.credits,
      equivalency: equivalency(ext.topics_covered, code), focus: focus(ext.topics_covered, code) }))
    .sort((a, b) => Math.min(b.equivalency, b.focus) - Math.min(a.equivalency, a.focus)
      || b.equivalency - a.equivalency || a.course_code.localeCompare(b.course_code))
    .slice(0, 3);
}

export function courseTitle(course: string): string {
  return COURSES[course]?.title ?? course;
}

/** The same decision as app_evaluate_transfer() (010): credit when coverage and focus are both >= 70% with enough
 *  credit hours, else petition details. */
export function evaluateTransfer(user: string, ext: Extraction, course: string, transfers: MockTransfer[]):
  { kind: "credited"; equivalency: number; focus: number } | { kind: "petition"; equivalency: number; focus: number; justification: string;
    matched: string[]; missing: string[] } | { kind: "error"; code: string } {
  const c = COURSES[course];
  if (!c) return { kind: "error", code: "E_NOT_FOUND" };
  const passedAlready = (TRANSCRIPTS[user] ?? []).some(([code, , grade]) => code === course && !NOT_PASSED.has(grade));
  if (passedAlready || transfers.some((t) => t.course_code === course)) return { kind: "error", code: "E_ALREADY_CREDITED" };
  const want = COURSE_TOPICS[course] ?? [];
  const eq = equivalency(ext.topics_covered, course);
  const fo = focus(ext.topics_covered, course);
  if (want.length && eq >= TRANSFER_THRESHOLD && fo >= TRANSFER_THRESHOLD && ext.credit_hours >= c.credits) {
    return { kind: "credited", equivalency: eq, focus: fo };
  }
  const matched = want.filter((t) => ext.topics_covered.includes(t)).map((t) => TOPIC_LABELS[t]);
  const missing = want.filter((t) => !ext.topics_covered.includes(t)).map((t) => TOPIC_LABELS[t]);
  const why = !want.length ? "the catalog has no topic list for this course, so it cannot be compared automatically"
    : eq < TRANSFER_THRESHOLD ? `topic equivalency is ${Math.round(eq * 100)}%, below the 70% automatic threshold`
      : fo < TRANSFER_THRESHOLD ? `only ${Math.round(fo * 100)}% of the external course's topics belong to this course, below the 70% automatic threshold`
      : `the external course has ${ext.credit_hours} credit hours, fewer than the ${c.credits} NVTU credits`;
  const justification = (`Transfer credit request: ${ext.course_code} (${ext.credit_hours} credit hours) for ${course} ${c.title} `
    + `(${c.credits} credits). Not granted automatically: ${why}. Covered NVTU topics: ${matched.join(", ") || "none"}. `
    + `Missing: ${missing.join(", ") || "none"}.`).slice(0, 1000);
  return { kind: "petition", equivalency: eq, focus: fo, justification, matched, missing };
}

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

export function mockRecord(user: string, sections: Record<string, MockSection>, enrolled: Set<string>,
  transfers: MockTransfer[] = []): RecordData | null {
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
  for (const t of transfers) {                     // credit, no grade points; meets any prerequisite grade
    best[t.course_code] = Math.max(best[t.course_code] ?? 0, 4.0);
    passed.add(t.course_code);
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
    completed: [
      ...tr.map(([course, term, grade]) => ({
        course_code: course, title: COURSES[course]?.title ?? course, credits: COURSES[course]?.credits ?? 0,
        term, grade, passed: !NOT_PASSED.has(grade),
      })),
      ...transfers.map((t) => ({ course_code: t.course_code, title: courseTitle(t.course_code),
        credits: COURSES[t.course_code]?.credits ?? 0, term: "Transfer", grade: "TR", passed: true })),
    ],
    transfers: transfers.map((t) => ({ course_code: t.course_code, title: courseTitle(t.course_code),
      credits: COURSES[t.course_code]?.credits ?? 0, external_code: t.external_code, equivalency: t.equivalency,
      decided_by: t.decided_by })),
    eligible, blocked,
  };
}
