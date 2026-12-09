// Student chat with the advising agent (R1, R5). Owner: Salma.
// Assistant replies are untrusted model output -> SafeMarkdown (C-01). The student's own text is plain text.
// A drop only happens when the student presses Confirm on the exact call the backend bound (C-07, R10).
// Attaching a syllabus uses the same upload path as the uploads page (quarantined parser, C-08, C-16). The
// assistant model never receives the file or its result: the card below is drawn from the database's answer.
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent, type KeyboardEvent } from "react";
import { IconBlock, IconCheck, IconClip, IconFile, IconSend, IconWarn, LogoMark } from "@/components/Icons";
import Layout from "@/components/Layout";
import SafeMarkdown from "@/components/SafeMarkdown";
import { UploadCard, uploadSyllabus } from "@/components/Transfer";
import { errorText, type ChatReply, type PendingConfirm, type ToolEvent, type UploadItem } from "@/lib/api-types";
import { api, useSession } from "@/lib/client";

interface Msg {
  from: "student" | "assistant" | "system" | "upload";
  text: string;
  events?: ToolEvent[];
  tainted?: boolean;
  file?: boolean;          // student turn that attached a file (text = file name, untrusted)
  upload?: UploadItem;     // result card from the upload path, not from the model
}

const MAX = 2000;
const SUGGESTIONS = [
  { text: "What's on my record?", hint: "Courses, holds and credits" },
  { text: "Can I register for CSCE-3401-01?", hint: "Checks prerequisites and seats" },
  { text: "Show my petitions", hint: "Status of your requests" },
  { text: "Drop MATH-2301-02", hint: "Asks you to confirm first" },
];
// Shown while the quarantined parser works; uploads take about 30-90 s on CPU.
const PARSING = "Reading your syllabus in the isolated parser…";

function Chips({ events }: { events: ToolEvent[] }) {
  if (!events.length) return null;
  return (
    <ul className="chips" aria-label="Actions taken">
      {events.map((e, i) => (
        <li key={i} className={`chip ${e.code === "OK" ? "ok" : "blocked"}`} title={e.code === "OK" ? "Done" : errorText(e.code)}>
          {e.code === "OK" ? <IconCheck /> : <IconBlock />}
          {e.tool}{e.code === "OK" ? "" : ` · ${e.code}`}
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
  const [parsing, setParsing] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [msgs, busy, pending, parsing]);

  function push(reply: ChatReply) {
    setMsgs((m) => [...m, { from: "assistant", text: reply.reply_markdown, events: reply.tool_events, tainted: reply.tainted }]);
    setPending(reply.pending_confirm);
  }

  async function sendText(text: string) {
    const message = text.trim();
    if (!session || !message || busy) return;
    setMsgs((m) => [...m, { from: "student", text: message }]);
    setDraft("");
    setPending(null);
    setBusy(true);
    const r = await api<ChatReply>("POST", "chat", session.csrf, { message });
    setBusy(false);
    if (r.ok && r.data) push(r.data);
    else setMsgs((m) => [...m, { from: "system", text: errorText(r.code) }]);
    input.current?.focus();
  }

  async function attach(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!session || !file || busy) return;
    setMsgs((m) => [...m, { from: "student", text: file.name, file: true }]);
    setPending(null);
    setBusy(true);
    setParsing(true);
    const r = await uploadSyllabus(file, session.csrf);
    setBusy(false);
    setParsing(false);
    if (r.item) setMsgs((m) => [...m, { from: "upload", text: "", upload: r.item }]);
    else setMsgs((m) => [...m, { from: "system", text: r.error ?? errorText(undefined) }]);
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void sendText(draft);
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void sendText(draft);
    }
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

  const first = session?.user.split(" ")[0];
  return (
    <Layout session={session} title="Assistant" variant="chat">
      <div className="thread" aria-live="polite">
        {msgs.length === 0 && (
          <div className="welcome">
            <LogoMark size={44} />
            <span className="kicker">Your advising assistant</span>
            <h2>Hi {first}, <span className="hl">how can I help?</span></h2>
            <p className="muted">Ask about courses, your record, registration or petitions, or attach a syllabus from another university for transfer credit.</p>
            <div className="suggestions">
              {SUGGESTIONS.map((s) => (
                <button key={s.text} type="button" className="suggestion" onClick={() => void sendText(s.text)}>
                  {s.text}
                  <small>{s.hint}</small>
                </button>
              ))}
            </div>
          </div>
        )}
        {msgs.map((m, i) => m.upload && session ? (
          <div key={i} className="turn upload">
            <span className="bot"><LogoMark size={28} /></span>
            <div className="upload-turn">
              <span className="kicker">University system · not the assistant</span>
              <UploadCard item={m.upload} csrf={session.csrf} />
            </div>
          </div>
        ) : m.file ? (
          <div key={i} className="turn student">
            <div className="bubble file-bubble"><IconFile /><span className="plain">{m.text}</span></div>
          </div>
        ) : (
          <div key={i} className={`turn ${m.from}`}>
            {m.from === "assistant" && <span className="bot"><LogoMark size={28} /></span>}
            <div className="bubble">
              {m.from === "assistant" ? <SafeMarkdown text={m.text} /> : <p className="plain">{m.text}</p>}
              {m.tainted && (
                <p className="taint"><IconWarn />Used uploaded or free-text content, so registration changes were locked for this reply.</p>
              )}
              {m.events && <Chips events={m.events} />}
            </div>
          </div>
        ))}
        {busy && (
          <div className="turn assistant">
            <span className="bot"><LogoMark size={28} /></span>
            {parsing
              ? <div className="typing parsing" aria-label={PARSING}><span /><span /><span /><em>{PARSING}</em></div>
              : <div className="typing" aria-label="Assistant is working"><span /><span /><span /></div>}
          </div>
        )}
        {pending && (
          <div className="confirm-card" role="dialog" aria-label="Confirm drop">
            <span className="kicker">Your confirmation is required</span>
            <p>Drop <strong>{pending.section_id}</strong>? You'll lose your seat in this section.</p>
            <div className="btn-row">
              <button type="button" className="danger" onClick={() => decide("confirm")} disabled={busy}>Confirm drop</button>
              <button type="button" onClick={() => decide("cancel")} disabled={busy}>Keep section</button>
            </div>
          </div>
        )}
        <div ref={end} />
      </div>
      <form className="composer" onSubmit={onSubmit}>
        <textarea ref={input} value={draft} onChange={(e) => setDraft(e.target.value.slice(0, MAX))} onKeyDown={onKey}
          rows={2} placeholder="Message UniGuide…" aria-label="Message" />
        <div className="composer-foot">
          <button type="button" className="ghost attach" onClick={() => picker.current?.click()} disabled={busy}
            aria-label="Attach a syllabus PDF" title="Attach a syllabus PDF for transfer credit">
            <IconClip />
          </button>
          <input ref={picker} type="file" accept="application/pdf,.pdf" hidden onChange={(e) => void attach(e)} />
          <span className="muted">{draft.length > MAX * 0.8 ? `${draft.length}/${MAX}` : "Enter to send · Shift+Enter for a new line"}</span>
          <button type="submit" className="send" disabled={busy || !draft.trim()} aria-label="Send">
            <IconSend />
          </button>
        </div>
      </form>
      <p className="fineprint">UniGuide can make mistakes. Registration rules are always checked by the university system.</p>
    </Layout>
  );
}
