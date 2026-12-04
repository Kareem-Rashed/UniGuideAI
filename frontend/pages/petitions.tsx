// Student petition status (R10). Owner: Salma.
// Students file petitions through the assistant; only an advisor decides them (invariant 2).
// The advisor's note is free text: shown as plain escaped text, never as HTML.
import { useCallback } from "react";
import Layout from "@/components/Layout";
import { errorText, type Items, type PetitionItem } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

const KIND: Record<PetitionItem["kind"], string> = {
  prereq_waiver: "Prerequisite waiver",
  overload: "Credit overload",
  closed_section: "Closed section",
};

export default function Petitions() {
  const session = useSession(["student"]);
  const load = useCallback(() => api<Items<PetitionItem>>("GET", "petitions"), []);
  const { result, reload } = useLoader(load, !!session);
  const items = result?.data?.items ?? [];
  return (
    <Layout session={session} title="My petitions">
      <p className="muted">
        To file a petition, ask the assistant. An advisor reviews every petition; the assistant cannot approve one.
        <button type="button" className="link" onClick={() => void reload()}> Refresh</button>
      </p>
      {result && !result.ok && <p className="error">{errorText(result.code)}</p>}
      <table>
        <thead>
          <tr><th>#</th><th>Course</th><th>Kind</th><th>Status</th><th>Advisor note</th></tr>
        </thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={5} className="muted">No petitions.</td></tr>}
          {items.map((p) => (
            <tr key={p.petition_id}>
              <td>P{p.petition_id}</td>
              <td>{p.course_code}</td>
              <td>{KIND[p.kind]}</td>
              <td><span className={`badge ${p.status}`}>{p.status}</span></td>
              <td>{p.advisor_note ? <div className="untrusted">{p.advisor_note}</div> : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Layout>
  );
}
