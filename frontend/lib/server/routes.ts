// BFF route allow-list (decision 10; C-04 for T-02, C-01 for T-03, C-15 for T-21). Owner: Salma.
// The BFF forwards ONLY these method + path pairs, only for the listed roles. Anything else is 404.
// The backend re-checks the role from the JWT; this list is defense in depth, not the control of record.
import type { Role } from "./session";

export interface Route {
  method: "GET" | "POST";
  pattern: RegExp;           // matched against the path after /api/
  roles: readonly Role[];
  backend: (m: RegExpMatchArray) => string;
  validate?: (body: unknown) => boolean;
}

const ID = "([0-9]{1,10})";
const UPLOAD_ID = "([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9]{1,10})";   // uuid (live) or number (mock)
const COURSE_CODE = /^[A-Z]{4}-[0-9]{4}$/;
const MAX_MESSAGE = 2000;
const MAX_NOTE = 1000;
const MAX_UPLOAD_B64 = Math.ceil((2 * 1024 * 1024) / 3) * 4; // 2 MB file (C-16), base64-encoded

const isObj = (b: unknown): b is Record<string, unknown> => typeof b === "object" && b !== null && !Array.isArray(b);
const str = (v: unknown, max: number) => typeof v === "string" && v.length > 0 && v.length <= max;

export const ROUTES: readonly Route[] = [
  // student
  { method: "POST", pattern: /^chat$/, roles: ["student"], backend: () => "/v1/chat",
    validate: (b) => isObj(b) && str(b.message, MAX_MESSAGE) },
  { method: "POST", pattern: /^chat\/confirm$/, roles: ["student"], backend: () => "/v1/chat/confirm",
    validate: (b) => isObj(b) && str(b.confirm_id, 128) && (b.decision === "confirm" || b.decision === "cancel") },
  { method: "GET", pattern: /^uploads$/, roles: ["student"], backend: () => "/v1/uploads" },
  { method: "POST", pattern: /^uploads$/, roles: ["student"], backend: () => "/v1/uploads",
    validate: (b) => isObj(b) && str(b.filename, 200) && str(b.content_b64, MAX_UPLOAD_B64)
      && (b.target_course === undefined || (typeof b.target_course === "string" && /^[A-Z]{4}-[0-9]{4}$/.test(b.target_course))) },
  // The student confirms which NVTU course an uploaded syllabus should count for; the database decides (009, 008).
  { method: "POST", pattern: new RegExp(`^uploads/${UPLOAD_ID}/transfer$`), roles: ["student"],
    backend: (m) => `/v1/uploads/${m[1]}/transfer`,
    validate: (b) => isObj(b) && typeof b.course_code === "string" && COURSE_CODE.test(b.course_code) },
  { method: "GET", pattern: /^petitions$/, roles: ["student"], backend: () => "/v1/petitions" },
  { method: "GET", pattern: /^record$/, roles: ["student"], backend: () => "/v1/record" },

  // advisor (R10: the only place a petition is decided; POST + CSRF + advisor JWT)
  { method: "GET", pattern: /^advisor\/petitions$/, roles: ["advisor"], backend: () => "/v1/advisor/petitions" },
  { method: "POST", pattern: new RegExp(`^advisor/petitions/${ID}/decision$`), roles: ["advisor"],
    backend: (m) => `/v1/advisor/petitions/${m[1]}/decision`,
    validate: (b) => isObj(b) && (b.decision === "approved" || b.decision === "rejected")
      && (b.note === undefined || (typeof b.note === "string" && b.note.length <= MAX_NOTE)) },

  // admin (C-15 two-admin catalog approval, kill switch flow 19, audit viewer)
  { method: "GET", pattern: /^admin\/catalog\/requests$/, roles: ["admin"], backend: () => "/v1/admin/catalog/requests" },
  { method: "POST", pattern: /^admin\/catalog\/requests$/, roles: ["admin"], backend: () => "/v1/admin/catalog/requests",
    validate: (b) => isObj(b) && isObj(b.catalog) },
  { method: "POST", pattern: new RegExp(`^admin/catalog/requests/${ID}/(approve|reject)$`), roles: ["admin"],
    backend: (m) => `/v1/admin/catalog/requests/${m[1]}/${m[2]}`, validate: (b) => isObj(b) },
  { method: "GET", pattern: /^admin\/kill-switch$/, roles: ["admin"], backend: () => "/v1/admin/kill-switch" },
  { method: "POST", pattern: /^admin\/kill-switch$/, roles: ["admin"], backend: () => "/v1/admin/kill-switch",
    validate: (b) => isObj(b) && typeof b.on === "boolean" },
  { method: "GET", pattern: /^admin\/audit$/, roles: ["admin"], backend: () => "/v1/admin/audit" },
];

export function matchRoute(method: string, path: string): { route: Route; match: RegExpMatchArray } | null {
  for (const route of ROUTES) {
    if (route.method !== method) continue;
    const match = path.match(route.pattern);
    if (match) return { route, match };
  }
  return null;
}
