// Agent kill switch (flow 19, C-05 / invariant 10). Owner: Salma.
// When ON, Tool dispatch refuses every DB write and MCP call (E_KILL_SWITCH); read-only answers still work.
// Dispatch fails closed: if it cannot read the flag it treats the switch as ON.
import { useCallback, useState } from "react";
import Layout from "@/components/Layout";
import { errorText, type KillSwitchState } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

export default function KillSwitch() {
  const session = useSession(["admin"]);
  const load = useCallback(() => api<KillSwitchState>("GET", "admin/kill-switch"), []);
  const { result, reload } = useLoader(load, !!session);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const state = result?.data;

  async function set(on: boolean) {
    if (!session) return;
    if (!on && !window.confirm("Resume the agent's side-effecting actions?")) return;
    setBusy(true);
    setError(null);
    const r = await api<KillSwitchState>("POST", "admin/kill-switch", session.csrf, { on });
    setBusy(false);
    if (!r.ok) setError(errorText(r.code));
    void reload();
  }

  return (
    <Layout session={session} title="Kill switch">
      {result && !result.ok && <p className="error">{errorText(result.code)}</p>}
      {state && (
        <div className="card">
          <p>
            Agent actions are <span className={`badge ${state.on ? "on" : "ok"}`}>{state.on ? "STOPPED" : "running"}</span>
          </p>
          {state.updated_at && <p className="muted">Last changed by {state.updated_by} at {new Date(state.updated_at).toLocaleString()}</p>}
          <p className="muted">
            Stopping blocks every registration, drop, petition and email the agent attempts. Students can still ask questions.
            See docs/runbook.md for when to use it.
          </p>
          {state.on
            ? <button type="button" disabled={busy} onClick={() => set(false)}>Resume agent actions</button>
            : <button type="button" className="danger" disabled={busy} onClick={() => set(true)}>Stop agent actions</button>}
          {error && <p className="error" role="alert">{error}</p>}
        </div>
      )}
    </Layout>
  );
}
