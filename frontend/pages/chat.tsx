// Student chat with the advising agent (R1, R5). Owner: Salma.
// Assistant replies are untrusted model output -> SafeMarkdown (C-01). The student's own text is plain text.
// A drop only happens when the student presses Confirm on the exact call the backend bound (C-07, R10).
import { useState, type FormEvent } from "react";
import Layout from "@/components/Layout";
import SafeMarkdown from "@/components/SafeMarkdown";
import { errorText, type ChatReply, type PendingConfirm, type ToolEvent } from "@/lib/api-types";
import { api, useSession } from "@/lib/client";

interface Msg {
  from: "student" | "assistant" | "system";
  text: string;
  events?: ToolEvent[];
  tainted?: boolean;
}

const MAX = 2000;

function Events({ events }: { events: ToolEvent[] }) {
  if (!events.length) return null;
  return (
    <ul className="events">
      {events.map((e, i) => (
        <li key={i} className={e.code === "OK" ? "ok" : "blocked"} title={e.code === "OK" ? undefined : errorText(e.code)}>
          {e.tool} → {e.code}
        </li>
      ))}
    </ul>
  );
}

export default function Chat() {
  const session = useSession(["student"]);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<PendingConfirm | null>(null);

  function push(reply: ChatReply) {
    setMsgs((m) => [...m, { from: "assistant", text: reply.reply_markdown, events: reply.tool_events, tainted: reply.tainted }]);
    setPending(reply.pending_confirm);
  }

  async function send(e: FormEvent) {
    e.preventDefault();
    const message = draft.trim();
    if (!session || !message || busy) return;
    setMsgs((m) => [...m, { from: "student", text: message }]);
    setDraft("");
    setPending(null);
    setBusy(true);
    const r = await api<ChatReply>("POST", "chat", session.csrf, { message });
    setBusy(false);
    if (r.ok && r.data) push(r.data);
    else setMsgs((m) => [...m, { from: "system", text: errorText(r.code) }]);
  }

  async function decide(decision: "confirm" | "cancel") {
    if (!session || !pending) return;
    const { confirm_id } = pending;
    setPending(null);
    setBusy(true);
    const r = await api<ChatReply>("POST", "chat/confirm", session.csrf, { confirm_id, decision });
    setBusy(false);
    if (r.ok && r.data) push(r.data);
    else setMsgs((m) => [...m, { from: "system", text: errorText(r.code) }]);
  }

  return (
    <Layout session={session} title="Advising assistant">
      <div className="chat">
        {msgs.length === 0 && (
          <p className="muted">Ask about courses, your record, registering or dropping a section, or petitions.</p>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`msg ${m.from}`}>
            {m.from === "assistant" ? <SafeMarkdown text={m.text} /> : <p className="plain">{m.text}</p>}
            {m.tainted && <p className="taint">This answer used uploaded or free-text content, so registration changes are blocked for this turn.</p>}
            {m.events && <Events events={m.events} />}
          </div>
        ))}
        {pending && (
          <div className="card confirm" role="dialog" aria-label="Confirm drop">
            <p>Drop <strong>{pending.section_id}</strong>? This removes you from the section and frees your seat.</p>
            <button type="button" className="danger" onClick={() => decide("confirm")} disabled={busy}>Confirm drop</button>
            <button type="button" onClick={() => decide("cancel")} disabled={busy}>Keep the section</button>
          </div>
        )}
      </div>
      <form className="composer" onSubmit={send}>
        <textarea value={draft} onChange={(e) => setDraft(e.target.value.slice(0, MAX))} rows={3}
          placeholder="e.g. Can I register for CSCE-3401-01?" aria-label="Message" />
        <div className="row">
          <span className="muted">{draft.length}/{MAX}</span>
          <button type="submit" disabled={busy || !draft.trim()}>{busy ? "Working…" : "Send"}</button>
        </div>
      </form>
    </Layout>
  );
}
