// Agent kill switch (flow 19, C-05 / invariant 10). Owner: Salma.
// When ON, Tool dispatch refuses every DB write and MCP call (E_KILL_SWITCH); read-only answers still work.
// Dispatch fails closed: if it cannot read the flag it treats the switch as ON.
import { useCallback, useState } from "react";
import { IconPower } from "@/components/Icons";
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
    <Layout session={session} title="Kill switch" subtitle="Stop every action the agent can take, instantly. Questions keep working.">
      {result && !result.ok && <div className="notice bad">{errorText(result.code)}</div>}
      {state && (
        <>
          <div className={`card switch-card ${state.on ? "stopped" : "running"}`}>
            <div className="switch-state">
              <span className={`switch-orb ${state.on ? "stopped" : "running"}`}><IconPower /></span>
              <div>
                <span className="kicker on-dark">Agent status</span>
                <div className="switch-title">{state.on ? "Agent actions are stopped" : "Agent actions are running"}</div>
                <p className="muted">
                  {state.updated_at ? `Last changed by ${state.updated_by} · ${new Date(state.updated_at).toLocaleString()}` : "Never changed"}
                </p>
              </div>
            </div>
            {state.on
              ? <button type="button" className="primary" disabled={busy} onClick={() => set(false)}>Resume actions</button>
              : <button type="button" className="danger" disabled={busy} onClick={() => set(true)}>Stop agent actions</button>}
          </div>
          {error && <div className="notice bad" role="alert">{error}</div>}
          <div className="table-wrap">
            <table className="kv">
              <tbody>
                <tr><th>Blocked while stopped</th><td>Registration, drops, petitions and emails (every database write and mail call)</td></tr>
                <tr><th>Still available</th><td>Questions about the catalog and the student's own record; advisor and admin pages</td></tr>
                <tr><th>If the flag can't be read</th><td>The system treats the switch as stopped (fails closed)</td></tr>
                <tr><th>When to use it</th><td>See the incident runbook, <code>docs/runbook.md</code></td></tr>
              </tbody>
            </table>
          </div>
        </>
      )}
    </Layout>
  );
}
