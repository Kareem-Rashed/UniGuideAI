// Response shapes the portal expects from the BFF (frontend half of contract 8, OpenAPI spec;
// owners Mikhael + Salma). Fields marked "untrusted" may hold text from students, advisors, files or
// the model: render them as plain React text, or through lib/sanitize.ts for Markdown. Never as HTML.

export type Role = "student" | "advisor" | "admin";

export interface SessionInfo {
  user: string;
  role: Role;
  csrf: string;
}

export interface ToolEvent {
  tool: string;
  code: string;            // "OK" or an E_* code from contracts/errors.py
}

export interface PendingConfirm {
  confirm_id: string;      // bound by the backend to this exact drop_section call (C-07)
  tool: "drop_section";
  section_id: string;
}

export interface ChatReply {
  reply_markdown: string;  // untrusted (model output): sanitize.ts only
  tool_events: ToolEvent[];
  pending_confirm: PendingConfirm | null;
  tainted: boolean;        // turn carried syllabus or free-text content (invariant 5)
}

export interface Extraction {
  course_code: string;
  credit_hours: number;
  topics_covered: string[];
  match_confidence: number;
}

export interface UploadItem {
  upload_id: string;
  filename: string;        // untrusted
  status: "pending" | "parsed" | "failed";
  created_at: string;
  extraction: Extraction | null;
  transfer?: TransferOutcome | null;   // set once a transfer was requested for an NVTU course
  suggestions?: TransferSuggestion[] | null;   // closest NVTU courses while no transfer is decided (009)
  code?: string;           // E_* when status is "failed"
}

/** One NVTU course the database ranked against an uploaded syllabus (009_transfer_suggest.sql). */
export interface TransferSuggestion {
  course_code: string;
  title: string;
  credits: number;
  equivalency: number;     // 0..1, share of the NVTU course's topics the syllabus covers (coverage)
  focus?: number;          // 0..1, share of the syllabus's topics that belong to this course (010)
}

/** Outcome of the database's transfer-credit rule for one upload (008, 010: coverage and focus both >= 70%). */
export interface TransferOutcome {
  course_code: string;
  outcome: "credited" | "petition" | "error";
  equivalency?: number;          // 0..1, share of the NVTU course's topics the syllabus covers
  focus?: number;                // 0..1, share of the syllabus's topics that belong to the course (010)
  petition_id?: number;
  petition_status?: PetitionStatus;
  code?: string;                 // E_* when outcome is "error"
}

export const TRANSFER_THRESHOLD = 0.7;

export type PetitionKind = "prereq_waiver" | "overload" | "closed_section" | "transfer_credit";
export const KIND_LABEL: Record<PetitionKind, string> = {
  prereq_waiver: "Prerequisite waiver",
  overload: "Credit overload",
  closed_section: "Closed section",
  transfer_credit: "Transfer credit",
};

export type PetitionStatus = "open" | "approved" | "rejected";

export interface PetitionItem {
  petition_id: number;
  course_code: string;
  kind: PetitionKind;
  status: PetitionStatus;
  advisor_note: string | null;   // untrusted
}

export interface SyllabusComparison {
  external_course_code: string;
  credit_hours: number;
  matched_topics: string[];
  missing_topics: string[];
  match_confidence: number;
  equivalency?: number | null;   // share of the NVTU course's topics covered (null: course has no topic list)
}

export interface AdvisorPetition {
  petition_id: number;
  student: string;               // student number, from D4
  course_code: string;
  kind: PetitionKind;
  status: PetitionStatus;
  justification: string;         // untrusted
  created_at: string;
  comparison: SyllabusComparison | null;  // structured fields only, never model prose (C-07)
}

export interface CatalogRequest {
  request_id: number;
  requested_by: string;
  approved_by: string | null;
  status: "pending" | "approved" | "rejected" | "applied";
  courses: number;
  sections: number;
  created_at: string;
}

export interface KillSwitchState {
  on: boolean;
  updated_by: string | null;
  updated_at: string | null;
}

export interface AuditRow {
  id: number;
  ts: string;
  actor: string;
  tool: string;
  verdict: string;
  code: string;
  args: string;                  // untrusted
  hash: string;
}

export interface Items<T> {
  items: T[];
}

export const ERROR_TEXT: Record<string, string> = {
  E_AUTH: "Please sign in again.",
  E_DENIED: "That action is not allowed for your role.",
  E_INVALID: "The request was not valid.",
  E_NOT_FOUND: "Not found.",
  E_TAINTED: "Registration changes are blocked in a turn that read uploaded or free-text content. Ask again in a new message.",
  E_CONFIRM_REQUIRED: "This needs your confirmation first.",
  E_UNKNOWN_TOOL: "The assistant tried an action that does not exist. Nothing was done.",
  E_PREREQ: "Prerequisites are not met.",
  E_CREDITS: "This would exceed the 18-credit limit.",
  E_SEATS: "The section is full.",
  E_HOLD: "There is a hold on your record.",
  E_ALREADY_CREDITED: "You already have credit for that course.",
  E_PETITION_CAP: "You already have 3 open petitions.",
  E_PETITION_RATE: "Petition limit for today reached.",
  E_KILL_SWITCH: "The assistant's actions are paused by an administrator.",
  E_BUDGET: "Usage limit reached. Try again later.",
  E_RATE_LIMIT: "Too many requests. Wait a minute.",
  E_UPSTREAM: "A service is unavailable. Try again later.",
  E_INTERNAL: "Something went wrong.",
};

export function errorText(code: string | undefined): string {
  return (code && ERROR_TEXT[code]) || "Something went wrong.";
}

// GET /v1/record: the signed-in student's own standing, courses and eligibility (backend/app/record/service.py).
export interface RecordCourse {
  course_code: string;
  title: string;          // catalog text (admin-written)
  credits: number;
}

export interface RecordData {
  student: { id: string; name: string; program: string };
  standing: {
    gpa: number | null;
    credits_earned: number;
    credits_registered: number;
    credit_limit: number;
    credits_left: number;
    holds: string[];
    can_register: boolean;
  };
  registered: (RecordCourse & { section_id: string; schedule: string })[];
  completed: (RecordCourse & { term: string; grade: string; passed: boolean })[];
  transfers: (RecordCourse & { external_code: string; equivalency: number; decided_by: string })[];
  eligible: (RecordCourse & {
    sections: { section_id: string; schedule: string; seats_left: number }[];
    needs_overload: boolean;
  })[];
  blocked: (RecordCourse & { reasons: string[] })[];   // "prereq:CSCE-2301" or "no_open_seat"
}

export function reasonText(reason: string): string {
  if (reason === "no_open_seat") return "No open seat";
  if (reason.startsWith("prereq:")) return `Needs ${reason.slice(7)} first`;
  return reason;
}
