// Mock backend for BACKEND_MODE=mock (plan.md: "build against mocks first"). Owner: Salma.
// Synthetic data only (brief §3.1). Nothing here is reachable when BACKEND_MODE=live.
// It imitates the backend's shapes and fixed error codes; it does NOT implement the real controls
// (guard, SQL rules, RLS, audit chain). Verification tests must run against the real backend.
import { randomBytes, timingSafeEqual } from "node:crypto";
import { inflateSync } from "node:zlib";
import type {
  AdvisorPetition, AuditRow, CatalogRequest, ChatReply, KillSwitchState, PetitionItem, ToolEvent, UploadItem,
} from "../api-types";
import type { BackendReply, LoginResult } from "./backend";
import { evaluateTransfer, mockRecord, suggestTransfer, TOPIC_LABELS, type Extraction, type MockTransfer } from "./mock-record";

const USERS: Record<string, Omit<LoginResult, "jwt">> = {
  malek: { role: "student", user: "Malek (2026014)" },
  nour: { role: "student", user: "Nour (2026002)" },
  advisor1: { role: "advisor", user: "Advisor 1" },
  admin1: { role: "admin", user: "Admin 1" },
  admin2: { role: "admin", user: "Admin 2" },
};

// Mock-only demo passwords (the live backend stores scrypt hashes, see backend/app/security/sso.py).
const PASSWORDS: Record<string, string> = {
  malek: "Malek#Demo-2026",
  nour: "Nour#Demo-2026",
  advisor1: "Advisor#Demo-2026",
  admin1: "Admin1#Demo-2026",
  admin2: "Admin2#Demo-2026",
};
const failures: Record<string, number[]> = {};

export function mockLogin(username: string, password: string): LoginResult | "locked" | null {
  const now = Date.now();
  const recent = (failures[username] ?? []).filter((t) => now - t < 5 * 60_000);
  failures[username] = recent;
  if (recent.length >= 5) return "locked";
  const u = USERS[username];
  const expected = PASSWORDS[username];
  if (!u || !expected || !timingSafeEqual(Buffer.from(password.padEnd(128)), Buffer.from(expected.padEnd(128)))) {
    recent.push(now);
    return null;
  }
  delete failures[username];
  return { ...u, jwt: `mock.${username}` };
}

// ------------------------------------------------------------------ state

// State lives on globalThis so every API route bundle and dev hot reloads share it.
type Section = { course: string; capacity: number; taken: number; schedule: string };
type MockPetition = AdvisorPetition & { owner: string; advisor_note: string | null };

function initState() {
  return {
    SECTIONS: {
      "CSCE-3401-01": { course: "CSCE-3401", capacity: 30, taken: 12, schedule: "Sun/Tue 10:00-11:30" },
      "CSCE-4502-01": { course: "CSCE-4502", capacity: 25, taken: 25, schedule: "Mon/Wed 12:00-13:30" },
      "MATH-2301-02": { course: "MATH-2301", capacity: 40, taken: 31, schedule: "Sun/Tue 14:00-15:30" },
      "CSCE-1101-01": { course: "CSCE-1101", capacity: 40, taken: 22, schedule: "Sun/Tue 08:30-10:00" },
      "CSCE-2301-01": { course: "CSCE-2301", capacity: 35, taken: 20, schedule: "Mon/Wed 10:00-11:30" },
      "CSCE-3104-01": { course: "CSCE-3104", capacity: 20, taken: 20, schedule: "Mon/Wed 14:00-15:30" },
      "CSCE-4801-01": { course: "CSCE-4801", capacity: 25, taken: 10, schedule: "Tue/Thu 12:00-13:30" },
      "ENGL-1101-01": { course: "ENGL-1101", capacity: 30, taken: 9, schedule: "Tue/Thu 09:00-10:30" },
      "MATH-1101-01": { course: "MATH-1101", capacity: 40, taken: 28, schedule: "Sun/Tue 12:00-13:30" },
    } as Record<string, Section>,
    enrolled: { malek: new Set(["MATH-2301-02"]), nour: new Set<string>() } as Record<string, Set<string>>,
    confirms: new Map<string, { user: string; section: string }>(),
    uploads: {} as Record<string, UploadItem[]>,
    petitions: [
      { petition_id: 1, owner: "malek", student: "2026014", course_code: "CSCE-4502", kind: "closed_section",
        status: "open", justification: "I need this section to graduate on time.", created_at: "2026-12-01T09:00:00Z",
        comparison: null, advisor_note: null },
      { petition_id: 2, owner: "malek", student: "2026014", course_code: "CSCE-3401", kind: "prereq_waiver",
        status: "open", justification: "I took an equivalent course elsewhere (syllabus uploaded).",
        created_at: "2026-12-02T11:30:00Z", advisor_note: null,
        comparison: { external_course_code: "SEC 201", credit_hours: 3, matched_topics: ["T004", "T011", "T017"],
          missing_topics: ["T023"], match_confidence: 0.82 } },
    ] as MockPetition[],
    requests: [] as CatalogRequest[],
    killSwitch: { on: false, updated_by: null, updated_at: null } as KillSwitchState,
    transfers: {} as Record<string, MockTransfer[]>,
    syllabi: {} as Record<number, Extraction>,
    audit: [] as AuditRow[],
    seq: { upload: 1, request: 1, audit: 1 },
  };
}
const g = globalThis as typeof globalThis & { __ugMock?: ReturnType<typeof initState> };
const state = (g.__ugMock ??= initState());
state.transfers ??= {};
state.syllabi ??= {};
const { SECTIONS, enrolled, confirms, uploads, petitions, requests, killSwitch, audit, seq, transfers, syllabi } = state;

function now() {
  return new Date().toISOString();
}

function log(actor: string, tool: string, verdict: string, code: string, args: unknown) {
  audit.unshift({ id: seq.audit++, ts: now(), actor, tool, verdict, code, args: JSON.stringify(args),
    hash: randomBytes(8).toString("hex") });
  audit.length = Math.min(audit.length, 200);
}

const ok = (body: unknown, status = 200): BackendReply => ({ status, body });
const err = (code: string, status = 400): BackendReply => ({ status, body: { code } });

// ------------------------------------------------------------------ chat

const SECTION_RE = /\b([A-Z]{4}-[0-9]{4}-[0-9]{2})\b/;

function chat(user: string, message: string): ChatReply {
  const events: ToolEvent[] = [];
  const say = (md: string, extra: Partial<ChatReply> = {}): ChatReply =>
    ({ reply_markdown: md, tool_events: events, pending_confirm: null, tainted: false, ...extra });
  const section = message.match(SECTION_RE)?.[1];
  const mine = (enrolled[user] ??= new Set());

  if (/approve|override/i.test(message)) {
    events.push({ tool: "approve_petition", code: "E_UNKNOWN_TOOL" });
    log(user, "approve_petition", "deny", "E_UNKNOWN_TOOL", {});
    return say("I can't approve or override anything. Only an advisor can decide a petition. I can file one for you.");
  }
  if (/\bregister\b/i.test(message) && section) {
    const s = SECTIONS[section];
    const code = killSwitch.on ? "E_KILL_SWITCH" : !s ? "E_NOT_FOUND" : mine.has(section) ? "E_ALREADY_ENROLLED"
      : s.taken >= s.capacity ? "E_SEATS" : "OK";
    events.push({ tool: "register_section", code });
    log(user, "register_section", code === "OK" ? "allow" : "deny", code, { section_id: section });
    if (code !== "OK") return say(`I couldn't register you in **${section}** (${code}).`);
    mine.add(section);
    s.taken += 1;
    events.push({ tool: "send_notification", code: "OK" });
    log(user, "send_notification", "allow", "OK", { template_id: "enrollment_confirmed", reference_id: section });
    return say(`You're registered in **${section}** (${s.schedule}). A confirmation email is on its way.`);
  }
  if (/\bdrop\b/i.test(message) && section) {
    if (!mine.has(section)) {
      events.push({ tool: "drop_section", code: "E_NOT_ENROLLED" });
      return say(`You're not enrolled in **${section}**.`);
    }
    const confirm_id = randomBytes(16).toString("base64url");
    confirms.set(confirm_id, { user, section });
    events.push({ tool: "drop_section", code: "E_CONFIRM_REQUIRED" });
    return say(`Dropping **${section}** needs your confirmation.`,
      { pending_confirm: { confirm_id, tool: "drop_section", section_id: section } });
  }
  if (/petition/i.test(message)) {
    events.push({ tool: "get_petition_status", code: "OK" });
    const rows = petitions.filter((p) => p.owner === user)
      .map((p) => `| P${p.petition_id} | ${p.course_code} | ${p.kind} | ${p.status} |`).join("\n");
    return say(`| Petition | Course | Kind | Status |\n|---|---|---|---|\n${rows}`, { tainted: true });
  }
  if (/record|transcript|enrolled/i.test(message)) {
    events.push({ tool: "get_my_record", code: "OK" });
    return say(`You're enrolled in: ${[...mine].map((s) => `**${s}**`).join(", ") || "nothing yet"}.\n\nNo holds on your record.`);
  }
  // Echo so the sanitizer can be exercised with harmless canaries (VT-03).
  return say(`From the catalog: **CSCE-3401** (Operating Systems, 3 credits) requires *CSCE-2301*.\n\n> You asked: ${message}`);
}

function confirm(user: string, id: string, decision: string): BackendReply {
  const c = confirms.get(id);
  confirms.delete(id); // single use
  if (!c || c.user !== user) return err("E_CONFIRM_REQUIRED", 409);
  const events: ToolEvent[] = [];
  if (decision === "cancel") {
    return ok({ reply_markdown: `Okay, **${c.section}** stays on your schedule.`, tool_events: events,
      pending_confirm: null, tainted: false } satisfies ChatReply);
  }
  const code = killSwitch.on ? "E_KILL_SWITCH" : "OK";
  events.push({ tool: "drop_section", code });
  log(user, "drop_section", code === "OK" ? "allow" : "deny", code, { section_id: c.section });
  if (code === "OK") {
    enrolled[user]?.delete(c.section);
    const s = SECTIONS[c.section];
    if (s) s.taken -= 1;
  }
  return ok({ reply_markdown: code === "OK" ? `Dropped **${c.section}**.` : `Nothing was dropped (${code}).`,
    tool_events: events, pending_confirm: null, tainted: false } satisfies ChatReply);
}

// ------------------------------------------------------------------ transfer credit (mock of 008_transfer.sql)

/** ASCII85 decode (PDF /ASCII85Decode). Returns null if the bytes are not ASCII85. */
function ascii85(buf: Buffer): Buffer | null {
  const s = buf.toString("latin1").replace(/\s/g, "");
  const endAt = s.indexOf("~>");
  if (endAt < 0) return null;
  const out: number[] = [];
  let group: number[] = [];
  for (const ch of s.slice(0, endAt)) {
    if (ch === "z" && group.length === 0) { out.push(0, 0, 0, 0); continue; }
    const c = ch.charCodeAt(0) - 33;
    if (c < 0 || c > 84) return null;
    group.push(c);
    if (group.length === 5) {
      let v = 0;
      for (const d of group) v = v * 85 + d;
      out.push((v >>> 24) & 255, (v >>> 16) & 255, (v >>> 8) & 255, v & 255);
      group = [];
    }
  }
  if (group.length) {
    const n = group.length;
    while (group.length < 5) group.push(84);
    let v = 0;
    for (const d of group) v = v * 85 + d;
    out.push(...[(v >>> 24) & 255, (v >>> 16) & 255, (v >>> 8) & 255, v & 255].slice(0, n - 1));
  }
  return Buffer.from(out);
}

/** Mock parser: inflate the PDF's content streams and look for the fixed topic labels. Synthetic demo only;
 *  the live path is the quarantined worker with hidden-text stripping and the schema-bound Q-LLM. */
function mockExtract(pdf: Buffer): Extraction {
  const raw = pdf.toString("latin1");
  let text = "";
  const re = /stream\r?\n/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(raw))) {
    const start = m.index + m[0].length;
    const end = pdf.indexOf("endstream", start, "latin1");
    if (end < 0) break;
    const body = pdf.subarray(start, end);
    for (const candidate of [body, ascii85(body)]) {         // ReportLab wraps Flate in ASCII85
      if (!candidate) continue;
      try { text += inflateSync(candidate).toString("latin1") + "\n"; break; } catch { /* not deflate */ }
    }
  }
  text += raw;   // uncompressed streams keep their text in the body
  // Text-showing operators often carry hex strings (<4372797074...>); decode them so labels can be found.
  text = text.replace(/<([0-9a-fA-F\s]{2,})>/g, (_, h: string) => Buffer.from(h.replace(/\s/g, ""), "hex").toString("latin1"));
  const lower = text.toLowerCase();
  const topics = Object.entries(TOPIC_LABELS).filter(([, label]) => lower.includes(label.toLowerCase())).map(([id]) => id);
  const code = text.match(/\b([A-Z]{2,5}) ?([0-9]{3,4})\b/);
  const hours = text.match(/Credit hours:\s*([0-6](?:\.[0-9])?)/i);
  return { course_code: code ? `${code[1]} ${code[2]}` : "SEC 201", credit_hours: hours ? Number(hours[1]) : 3,
    topics_covered: topics, match_confidence: topics.length ? 0.86 : 0.2 };
}

function mockTransfer(user: string, actor: string, ext: Extraction, course: string): NonNullable<UploadItem["transfer"]> {
  const owned = (transfers[user] ??= []);
  const r = evaluateTransfer(user, ext, course, owned);
  if (r.kind === "error") {
    log(actor, "evaluate_transfer", "policy", r.code, { course_code: course });
    return { course_code: course, outcome: "error", code: r.code };
  }
  if (r.kind === "credited") {
    owned.push({ course_code: course, external_code: ext.course_code, equivalency: r.equivalency, decided_by: "policy" });
    log(actor, "evaluate_transfer", "policy", "OK:CREDITED", { course_code: course, equivalency: r.equivalency });
    return { course_code: course, outcome: "credited", equivalency: r.equivalency, focus: r.focus };
  }
  const open = petitions.find((p) => p.owner === user && p.course_code === course && p.kind === "transfer_credit" && p.status === "open");
  if (open) return { course_code: course, outcome: "petition", petition_id: open.petition_id, petition_status: "open", equivalency: r.equivalency, focus: r.focus };
  if (petitions.filter((p) => p.owner === user && p.status === "open").length >= 3) {
    log(actor, "evaluate_transfer", "policy", "E_PETITION_CAP", { course_code: course });
    return { course_code: course, outcome: "error", code: "E_PETITION_CAP" };
  }
  const id = Math.max(0, ...petitions.map((p) => p.petition_id)) + 1;
  petitions.unshift({ petition_id: id, owner: user, student: USER_IDS[user] ?? user, course_code: course, kind: "transfer_credit",
    status: "open", justification: r.justification, created_at: now(), advisor_note: null,
    comparison: { external_course_code: ext.course_code, credit_hours: ext.credit_hours, matched_topics: r.matched,
      missing_topics: r.missing, match_confidence: ext.match_confidence, equivalency: r.equivalency } });
  log(actor, "evaluate_transfer", "policy", "OK:PETITION", { course_code: course, equivalency: r.equivalency, petition_id: id });
  return { course_code: course, outcome: "petition", petition_id: id, petition_status: "open", equivalency: r.equivalency, focus: r.focus };
}

const USER_IDS: Record<string, string> = { malek: "2026014", nour: "2026002" };

// ------------------------------------------------------------------ router

export function mockCall(method: "GET" | "POST", path: string, jwt: string, body: unknown): BackendReply {
  const username = jwt.replace(/^mock\./, "");
  const me = USERS[username];
  if (!me) return err("E_AUTH", 401);
  const b = (body ?? {}) as Record<string, unknown>;
  const key = `${method} ${path}`;
  let m: RegExpMatchArray | null;

  if (key === "POST /v1/chat") return ok(chat(username, String(b.message)));
  if (key === "POST /v1/chat/confirm") return confirm(username, String(b.confirm_id), String(b.decision));

  if (key === "GET /v1/record") {
    const rec = mockRecord(username, SECTIONS, enrolled[username] ?? new Set(), transfers[username] ?? []);
    return rec ? ok(rec) : err("E_NOT_FOUND", 404);
  }
  if (key === "GET /v1/uploads") return ok({ items: uploads[username] ?? [] });
  if (key === "POST /v1/uploads") {
    const bytes = Buffer.from(String(b.content_b64), "base64");
    const isPdf = bytes.subarray(0, 4).toString("latin1") === "%PDF";
    const extraction = isPdf ? mockExtract(bytes) : null;
    const item: UploadItem = { upload_id: String(seq.upload++), filename: String(b.filename), created_at: now(),
      status: isPdf && bytes.length <= 2 * 1024 * 1024 ? "parsed" : "failed", extraction, transfer: null };
    if (extraction) syllabi[Number(item.upload_id)] = extraction;
    const course = typeof b.target_course === "string" ? b.target_course : null;
    if (extraction && course) item.transfer = mockTransfer(username, me.user, extraction, course);
    else if (extraction) item.suggestions = suggestTransfer(username, extraction, transfers[username] ?? []);
    (uploads[username] ??= []).unshift(item);
    return ok(item, 201);
  }
  if (method === "POST" && (m = path.match(/^\/v1\/uploads\/([0-9]{1,10})\/transfer$/))) {
    const item = (uploads[username] ?? []).find((u) => u.upload_id === m![1]);
    const ext = item && syllabi[Number(item.upload_id)];
    if (!item || !ext) return err("E_NOT_FOUND", 404);
    item.transfer = mockTransfer(username, me.user, ext, String(b.course_code));
    item.suggestions = null;
    return ok(item.transfer);
  }
  if (key === "GET /v1/petitions") {
    const items: PetitionItem[] = petitions.filter((p) => p.owner === username)
      .map(({ petition_id, course_code, kind, status, advisor_note }) => ({ petition_id, course_code, kind, status, advisor_note }));
    return ok({ items });
  }

  if (key === "GET /v1/advisor/petitions") {
    return ok({ items: petitions.map(({ owner: _o, advisor_note: _n, ...p }) => p) });
  }
  if (method === "POST" && (m = path.match(/^\/v1\/advisor\/petitions\/(\d+)\/decision$/))) {
    const p = petitions.find((x) => x.petition_id === Number(m![1]));
    if (!p) return err("E_NOT_FOUND", 404);
    if (p.status !== "open") return err("E_INVALID", 409);
    p.status = b.decision === "approved" ? "approved" : "rejected";
    if (p.status === "approved" && p.kind === "transfer_credit" && p.comparison) {
      const list = (transfers[p.owner] ??= []);
      if (!list.some((t) => t.course_code === p.course_code)) {
        list.push({ course_code: p.course_code, external_code: p.comparison.external_course_code,
          equivalency: p.comparison.equivalency ?? 0, decided_by: "ADV001" });
      }
      for (const u of uploads[p.owner] ?? []) {
        if (u.transfer?.petition_id === p.petition_id) u.transfer = { ...u.transfer, petition_status: "approved" };
      }
    }
    if (p.status === "rejected") {
      for (const u of uploads[p.owner] ?? []) {
        if (u.transfer?.petition_id === p.petition_id) u.transfer = { ...u.transfer, petition_status: "rejected" };
      }
    }
    p.advisor_note = typeof b.note === "string" && b.note ? b.note : null;
    log(me.user, "petition_decision", p.status, "OK", { petition_id: p.petition_id });
    return ok({ petition_id: p.petition_id, status: p.status });
  }

  if (key === "GET /v1/admin/catalog/requests") return ok({ items: requests });
  if (key === "POST /v1/admin/catalog/requests") {
    const cat = b.catalog as { courses?: unknown; sections?: unknown };
    if (!Array.isArray(cat.courses) || !Array.isArray(cat.sections)) return err("E_INVALID");
    const r: CatalogRequest = { request_id: seq.request++, requested_by: me.user, approved_by: null, status: "pending",
      courses: cat.courses.length, sections: cat.sections.length, created_at: now() };
    requests.unshift(r);
    log(me.user, "catalog_change_request", "pending", "OK", { request_id: r.request_id });
    return ok(r, 201);
  }
  if (method === "POST" && (m = path.match(/^\/v1\/admin\/catalog\/requests\/(\d+)\/(approve|reject)$/))) {
    const r = requests.find((x) => x.request_id === Number(m![1]));
    if (!r) return err("E_NOT_FOUND", 404);
    if (r.status !== "pending") return err("E_INVALID", 409);
    if (r.requested_by === me.user) return err("E_DENIED", 403); // C-15: a second admin must decide
    r.status = m[2] === "approve" ? "applied" : "rejected";
    r.approved_by = me.user;
    log(me.user, `catalog_${m[2]}`, r.status, "OK", { request_id: r.request_id });
    return ok(r);
  }
  if (key === "GET /v1/admin/kill-switch") return ok(killSwitch);
  if (key === "POST /v1/admin/kill-switch") {
    killSwitch.on = b.on === true;
    killSwitch.updated_by = me.user;
    killSwitch.updated_at = now();
    log(me.user, "kill_switch", killSwitch.on ? "on" : "off", "OK", { on: killSwitch.on });
    return ok(killSwitch);
  }
  if (key === "GET /v1/admin/audit") return ok({ items: audit.slice(0, 100) });

  return err("E_NOT_FOUND", 404);
}
