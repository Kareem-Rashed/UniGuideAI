// Syllabus upload with status (R4 untrusted ingestion path). Owner: Salma.
// Client-side checks are for usability only; the backend and the quarantined worker re-check
// size, magic bytes and page count (C-16). Only the schema-validated extraction comes back (C-08):
// the raw syllabus text is never shown here or anywhere else.
import { useCallback, useState, type ChangeEvent } from "react";
import Layout from "@/components/Layout";
import { errorText, type Items, type UploadItem } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

const MAX_BYTES = 2 * 1024 * 1024;

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export default function Uploads() {
  const session = useSession(["student"]);
  const load = useCallback(() => api<Items<UploadItem>>("GET", "uploads"), []);
  const { result, reload } = useLoader(load, !!session);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !session) return;
    if (file.size > MAX_BYTES) return setMsg("The file is larger than 2 MB.");
    const buf = await file.arrayBuffer();
    if (new TextDecoder().decode(buf.slice(0, 4)) !== "%PDF") return setMsg("Only PDF files are accepted.");
    setBusy(true);
    setMsg(null);
    const r = await api<UploadItem>("POST", "uploads", session.csrf, { filename: file.name.slice(0, 200), content_b64: toBase64(buf) });
    setBusy(false);
    setMsg(r.ok ? "Uploaded. It is checked and parsed in an isolated worker." : errorText(r.code));
    void reload();
  }

  const items = result?.data?.items ?? [];
  return (
    <Layout session={session} title="Syllabus uploads">
      <div className="card">
        <label htmlFor="f">Upload an external course syllabus (PDF, up to 2 MB, 20 pages)</label>
        <input id="f" type="file" accept="application/pdf,.pdf" onChange={onFile} disabled={busy} />
        {msg && <p role="status">{msg}</p>}
      </div>
      {result && !result.ok && <p className="error">{errorText(result.code)}</p>}
      <table>
        <thead>
          <tr><th>File</th><th>Status</th><th>Course</th><th>Credits</th><th>Topics</th><th>Confidence</th></tr>
        </thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={6} className="muted">No uploads yet.</td></tr>}
          {items.map((u) => (
            <tr key={u.upload_id}>
              <td>{u.filename}</td>
              <td><span className={`badge ${u.status}`}>{u.status}</span></td>
              <td>{u.extraction?.course_code ?? "—"}</td>
              <td>{u.extraction?.credit_hours ?? "—"}</td>
              <td>{u.extraction?.topics_covered.join(", ") || "—"}</td>
              <td>{u.extraction ? `${Math.round(u.extraction.match_confidence * 100)}%` : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Layout>
  );
}
