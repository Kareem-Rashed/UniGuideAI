// Student record: standing, registered courses, completed courses, eligible courses. Owner: Salma.
// Read only. The backend builds it from the signed-in student's own rows (row-level security); registering
// still happens through the assistant, and the database rule decides (this page only explains it).
import { useCallback, useMemo, useState } from "react";
import { IconBook, IconRefresh } from "@/components/Icons";
import Layout from "@/components/Layout";
import { errorText, reasonText, type RecordData } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

type Tab = "registered" | "completed" | "eligible" | "blocked";

const HOLD_LABEL: Record<string, string> = { financial: "Financial", registrar: "Registrar", advising: "Advising" };

export default function Record() {
  const session = useSession(["student"]);
  const load = useCallback(() => api<RecordData>("GET", "record"), []);
  const { result, reload } = useLoader(load, !!session);
  const [tab, setTab] = useState<Tab>("registered");
  const [dept, setDept] = useState("");
  const [query, setQuery] = useState("");
  const rec = result?.ok ? result.data : null;

  const depts = useMemo(
    () => [...new Set([...(rec?.eligible ?? []), ...(rec?.blocked ?? [])].map((c) => c.course_code.slice(0, 4)))].sort(),
    [rec],
  );
  const match = (c: { course_code: string; title: string }) =>
    (!dept || c.course_code.startsWith(dept)) && `${c.course_code} ${c.title}`.toLowerCase().includes(query.trim().toLowerCase());
  const eligible = (rec?.eligible ?? []).filter(match);
  const blocked = (rec?.blocked ?? []).filter(match);

  const tabs: { id: Tab; label: string; n: number }[] = [
    { id: "registered", label: "Registered", n: rec?.registered.length ?? 0 },
    { id: "completed", label: "Completed", n: rec?.completed.length ?? 0 },
    { id: "eligible", label: "Eligible", n: rec?.eligible.length ?? 0 },
    { id: "blocked", label: "Not yet eligible", n: rec?.blocked.length ?? 0 },
  ];
  const s = rec?.standing;
  const transferOf = new Map((rec?.transfers ?? []).map((t) => [t.course_code, t]));

  return (
    <Layout session={session} title="My record" kicker="Student"
      subtitle={rec ? `${rec.student.name} (${rec.student.id}) · ${rec.student.program}` : "Your standing and courses."}
      actions={<button type="button" className="ghost" onClick={() => void reload()}><IconRefresh />Refresh</button>}>
      {result && !result.ok && <div className="notice bad">{errorText(result.code)}</div>}
      {s && (
        <>
          <div className="stats">
            <div className="stat navy"><div className="stat-label">GPA</div><div className="stat-value">{s.gpa === null ? "—" : s.gpa.toFixed(2)}</div></div>
            <div className="stat good"><div className="stat-label">Credits earned</div><div className="stat-value">{s.credits_earned}</div></div>
            <div className="stat"><div className="stat-label">Registered now</div>
              <div className="stat-value">{s.credits_registered}<small className="of"> / {s.credit_limit}</small></div></div>
            <div className={s.holds.length ? "stat alert" : "stat good"}>
              <div className="stat-label">Holds</div><div className="stat-value">{s.holds.length}</div></div>
          </div>
          {s.holds.length > 0 && (
            <div className="notice bad">
              Active hold: {s.holds.map((h) => HOLD_LABEL[h] ?? h).join(", ")}. Registration is closed until it is cleared.
              A petition cannot waive a hold.
            </div>
          )}
        </>
      )}

      <div className="tabs" role="tablist">
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={tab === t.id ? "tab on" : "tab"}
            onClick={() => setTab(t.id)}>{t.label}<span className="count">{t.n}</span></button>
        ))}
      </div>

      {(tab === "eligible" || tab === "blocked") && (
        <div className="filters">
          <input type="search" placeholder="Search by code or title" value={query} maxLength={60}
            onChange={(e) => setQuery(e.target.value)} aria-label="Search courses" />
          <select value={dept} onChange={(e) => setDept(e.target.value)} aria-label="Department">
            <option value="">All departments</option>
            {depts.map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        </div>
      )}

      {tab === "eligible" && (
        <p className="muted hint">You meet every prerequisite and a seat is open. To register, ask the assistant with the full section ID.</p>
      )}
      {tab === "blocked" && (
        <p className="muted hint">Courses with a missing prerequisite or no open seat. A petition can waive either through an advisor.</p>
      )}

      <div className="table-wrap">
        {tab === "registered" && (
          <table>
            <thead><tr><th>Section</th><th>Course</th><th>Credits</th><th>Schedule</th></tr></thead>
            <tbody>
              {rec && rec.registered.length === 0 && <tr><td colSpan={4} className="empty"><IconBook />Not registered in anything yet.</td></tr>}
              {rec?.registered.map((c) => (
                <tr key={c.section_id}><td><code>{c.section_id}</code></td><td>{c.title}</td><td>{c.credits}</td><td>{c.schedule}</td></tr>
              ))}
            </tbody>
          </table>
        )}
        {tab === "completed" && (
          <table>
            <thead><tr><th>Term</th><th>Course</th><th>Credits</th><th>Grade</th></tr></thead>
            <tbody>
              {rec && rec.completed.length === 0 && <tr><td colSpan={4} className="empty"><IconBook />No completed courses.</td></tr>}
              {rec?.completed.map((c) => {
                const t = c.grade === "TR" ? transferOf.get(c.course_code) : undefined;
                return (
                  <tr key={`${c.course_code}-${c.term}`}>
                    <td>{c.term}</td>
                    <td>
                      <code>{c.course_code}</code> {c.title}
                      {t && (
                        <div className="muted small">
                          Transfer from {t.external_code} · {Math.round(t.equivalency * 100)}% topic match ·{" "}
                          {t.decided_by === "policy" ? "credited automatically" : `approved by advisor ${t.decided_by}`}
                        </div>
                      )}
                    </td>
                    <td>{c.credits}</td>
                    <td><span className={`badge ${c.grade === "TR" ? "policy" : c.passed ? "approved" : "rejected"}`}>{c.grade}</span></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        {tab === "eligible" && (
          <table>
            <thead><tr><th>Course</th><th>Credits</th><th>Open sections</th></tr></thead>
            <tbody>
              {rec && eligible.length === 0 && <tr><td colSpan={3} className="empty"><IconBook />No matching eligible courses.</td></tr>}
              {eligible.map((c) => (
                <tr key={c.course_code}>
                  <td><code>{c.course_code}</code> {c.title}</td>
                  <td>{c.credits}{c.needs_overload && <span className="badge open">needs overload</span>}</td>
                  <td>{c.sections.map((x) => <div key={x.section_id}><code>{x.section_id}</code> · {x.schedule} · {x.seats_left} left</div>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {tab === "blocked" && (
          <table>
            <thead><tr><th>Course</th><th>Credits</th><th>Why not yet</th></tr></thead>
            <tbody>
              {rec && blocked.length === 0 && <tr><td colSpan={3} className="empty"><IconBook />Nothing matches.</td></tr>}
              {blocked.map((c) => (
                <tr key={c.course_code}>
                  <td><code>{c.course_code}</code> {c.title}</td><td>{c.credits}</td>
                  <td>{c.reasons.map((r) => <span key={r} className="badge open">{reasonText(r)}</span>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </Layout>
  );
}
