// Syllabus upload result and transfer-credit request, shared by the chat and the uploads page. Owner: Salma.
// Every field here comes from the schema-validated extraction or from the database (C-08): the raw syllabus
// text is never shown, and nothing here is model output. File names are untrusted and rendered as plain text.
// The student confirms the NVTU course; the database decides credit (coverage and focus both >= 70%) or an advisor
// petition (008, 009, 010).
import { useState } from "react";
import { IconBook, IconFile, IconInbox } from "@/components/Icons";
import Meter from "@/components/Meter";
import { errorText, TRANSFER_THRESHOLD, type TransferOutcome, type TransferSuggestion, type UploadItem } from "@/lib/api-types";
import { api } from "@/lib/client";

export const MAX_UPLOAD_BYTES = 2 * 1024 * 1024;
const COURSE_RE = /^[A-Z]{4}-[0-9]{4}$/;
const pct = (v: number | undefined) => `${Math.round((v ?? 0) * 100)}%`;

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** Usability checks only; the backend and the quarantined worker check everything again (C-16). */
export async function uploadSyllabus(file: File, csrf: string): Promise<{ item?: UploadItem; error?: string }> {
  if (file.size > MAX_UPLOAD_BYTES) return { error: "The file is larger than 2 MB." };
  const buf = await file.arrayBuffer();
  if (new TextDecoder().decode(buf.slice(0, 4)) !== "%PDF") return { error: "Only PDF files are accepted." };
  const r = await api<UploadItem>("POST", "uploads", csrf, { filename: file.name.slice(0, 200), content_b64: toBase64(buf) });
  return r.ok && r.data ? { item: r.data } : { error: errorText(r.code) };
}

export function TransferBadge({ t }: { t: TransferOutcome | null | undefined }) {
  if (!t) return <span className="muted">—</span>;
  if (t.outcome === "credited") return <span className="badge credited">Credited {t.course_code} · {pct(t.equivalency)}</span>;
  if (t.outcome === "petition") {
    const st = t.petition_status ?? "open";
    return <span className={`badge ${st}`}>Petition P{t.petition_id} · {st}</span>;
  }
  return <span className="badge rejected">{errorText(t.code)}</span>;
}

export function TransferResult({ t }: { t: TransferOutcome }) {
  if (t.outcome === "credited") {
    return (
      <div className="card result-card ok" role="status">
        <IconBook />
        <div>
          <h3>Transfer credit added</h3>
          <p>{t.course_code} is now on your record as transfer credit ({pct(t.equivalency)} topic equivalency).
            You are not registered for it this semester. It counts toward credits and prerequisites, not your GPA.</p>
          <Meter value={t.equivalency ?? 0} pass />
        </div>
      </div>
    );
  }
  if (t.outcome === "petition") {
    return (
      <div className="card result-card petition" role="status">
        <IconInbox />
        <div>
          <h3>Petition filed for your advisor</h3>
          <p>{petitionReason(t)} Petition P{t.petition_id} with the full comparison is now in your advisor&apos;s queue.</p>
          <Meter value={t.equivalency ?? 0} />
        </div>
      </div>
    );
  }
  return <div className="card result-card bad" role="status"><div><h3>No transfer decision</h3><p>{errorText(t.code)}</p></div></div>;
}

/** Why the rule sent this to the advisor (010: coverage and focus must both reach the threshold). */
function petitionReason(t: TransferOutcome): string {
  const need = pct(TRANSFER_THRESHOLD);
  if ((t.equivalency ?? 0) < TRANSFER_THRESHOLD) {
    return `${pct(t.equivalency)} of ${t.course_code}'s topics matched, below the ${need} needed for automatic credit.`;
  }
  if (t.focus !== undefined && t.focus < TRANSFER_THRESHOLD) {
    return `The syllabus covers ${pct(t.equivalency)} of ${t.course_code}'s topics, but only ${pct(t.focus)} of the syllabus is `
      + `about this course (${need} needed for automatic credit).`;
  }
  return "It did not meet the automatic transfer rule.";
}

/** Both directions of the topic match must reach the threshold for automatic credit (010). */
const twoWay = (s: TransferSuggestion) => s.equivalency >= TRANSFER_THRESHOLD && (s.focus ?? 0) >= TRANSFER_THRESHOLD;

/** What the rule will do for this suggestion, shown before the student confirms. */
function outlook(s: TransferSuggestion, hours: number) {
  return twoWay(s) && hours >= s.credits
    ? <span className="badge credited">Credited automatically</span>
    : <span className="badge open">Advisor decides</span>;
}

function TransferPicker({ item, csrf, onDecided }: {
  item: UploadItem; csrf: string; onDecided: (t: TransferOutcome) => void;
}) {
  const suggestions = item.suggestions ?? [];
  const [choice, setChoice] = useState(suggestions[0]?.course_code ?? "other");
  const [other, setOther] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const course = choice === "other" ? other.trim().toUpperCase() : choice;
  const valid = COURSE_RE.test(course);
  const hours = item.extraction?.credit_hours ?? 0;

  async function request() {
    if (!valid || busy) return;
    setBusy(true);
    setError(null);
    const r = await api<TransferOutcome>("POST", `uploads/${item.upload_id}/transfer`, csrf, { course_code: course });
    setBusy(false);
    if (r.ok && r.data) onDecided(r.data);
    else setError(errorText(r.code));
  }

  return (
    <div className="transfer-picker">
      <p className="picker-head">
        {suggestions.length
          ? "Closest NVTU courses by topic. Pick the one this should count for:"
          : "No NVTU course shares topics with this syllabus. Enter a course code to ask your advisor:"}
      </p>
      <div className="picker-options" role="radiogroup" aria-label="NVTU course">
        {suggestions.map((s) => (
          <label key={s.course_code} className={`picker-option${choice === s.course_code ? " on" : ""}`}>
            <input type="radio" name={`course-${item.upload_id}`} checked={choice === s.course_code}
              onChange={() => setChoice(s.course_code)} />
            <span className="picker-main">
              <span><strong>{s.course_code}</strong> {s.title} <span className="muted">· {s.credits} cr</span></span>
              <span className="picker-meter"><Meter value={s.equivalency} pass={twoWay(s)} inline />
                {pct(s.equivalency)} of the course covered · {pct(s.focus)} of the syllabus on-topic</span>
            </span>
            {outlook(s, hours)}
          </label>
        ))}
        <label className={`picker-option${choice === "other" ? " on" : ""}`}>
          <input type="radio" name={`course-${item.upload_id}`} checked={choice === "other"} onChange={() => setChoice("other")} />
          <span className="picker-main">
            Another NVTU course
            <input className="picker-other" value={other} placeholder="e.g. CSCE-3401" maxLength={9} autoComplete="off"
              onFocus={() => setChoice("other")} onChange={(e) => setOther(e.target.value)}
              aria-invalid={choice === "other" && other !== "" && !valid} aria-label="NVTU course code" />
          </span>
        </label>
      </div>
      <div className="btn-row">
        <button type="button" onClick={() => void request()} disabled={!valid || busy}>
          {busy ? "Checking…" : valid ? `Request transfer for ${course}` : "Choose a course"}
        </button>
        <span className="muted picker-note">The university system decides: if the syllabus covers {pct(TRANSFER_THRESHOLD)} of the
          course and {pct(TRANSFER_THRESHOLD)} of the syllabus is on-topic, it is credited; otherwise your advisor decides.
          It never registers you for a section.</span>
      </div>
      {error && <div className="notice bad" role="status">{error}</div>}
    </div>
  );
}

/** One upload: the four extracted fields, then either the transfer outcome or the course picker. */
export function UploadCard({ item, csrf, onChange }: { item: UploadItem; csrf: string; onChange?: (u: UploadItem) => void }) {
  const [cur, setCur] = useState(item);
  const e = cur.extraction;
  function decided(t: TransferOutcome) {
    const next = { ...cur, transfer: t, suggestions: null };
    setCur(next);
    onChange?.(next);
  }
  return (
    <div className="card upload-card">
      <div className="upload-head">
        <IconFile />
        <strong className="upload-name">{cur.filename}</strong>
        <span className={`badge ${cur.status}`}>{cur.status}</span>
      </div>
      {cur.status !== "parsed" || !e ? (
        <p className="muted">The isolated parser couldn&apos;t read this file{cur.code ? `: ${errorText(cur.code)}` : "."} Nothing was stored from it.</p>
      ) : (
        <>
          <dl className="upload-fields">
            <div><dt>Course</dt><dd>{e.course_code}</dd></div>
            <div><dt>Credits</dt><dd>{e.credit_hours}</dd></div>
            <div><dt>Topics</dt><dd>{e.topics_covered.length ? e.topics_covered.map((t) => <span key={t} className="tag">{t}</span>) : "none recognised"}</dd></div>
            <div><dt>Confidence</dt><dd>{pct(e.match_confidence)}</dd></div>
          </dl>
          {cur.transfer ? <TransferResult t={cur.transfer} /> : <TransferPicker item={cur} csrf={csrf} onDecided={decided} />}
        </>
      )}
    </div>
  );
}
