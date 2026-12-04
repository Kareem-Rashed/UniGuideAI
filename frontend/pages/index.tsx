// Public home page. Owner: Salma.
// Static marketing content only: no untrusted text is rendered here. The product preview is plain JSX.
import Link from "next/link";
import { useEffect, useState } from "react";
import {
  IconBlock, IconChat, IconCheck, IconDatabase, IconFile, IconInbox, IconPower, IconSend, IconShield,
  IconUpload, LogoMark,
} from "@/components/Icons";
import ThemeToggle from "@/components/ThemeToggle";
import type { SessionInfo } from "@/lib/api-types";
import { api, homeFor } from "@/lib/client";

const FEATURES = [
  { icon: <IconChat />, title: "Answers from the catalog", text: "Ask about any course, prerequisite or section and get answers grounded in the official NVTU catalog and your own record." },
  { icon: <IconCheck />, title: "Register in one message", text: "\"Put me in CSCE-3401-01.\" Seats, prerequisites, credit limits and holds are checked by the registration system itself." },
  { icon: <IconUpload />, title: "Transfer credit, faster", text: "Upload an external syllabus. An isolated parser extracts the course details your advisor needs to compare." },
  { icon: <IconInbox />, title: "Petitions go to people", text: "File a waiver or overload petition in chat. Only an advisor can decide it: the assistant has no way to approve anything." },
  { icon: <IconFile />, title: "Confirmations by email", text: "Every registration, drop and petition sends a fixed, template-only confirmation to the address on your record." },
  { icon: <IconPower />, title: "Always under control", text: "Administrators can stop every assistant action instantly, and every tool call is written to a tamper-evident audit log." },
];

const STEPS = [
  { n: "1", title: "Ask", text: "Type what you need in plain language: a question, a registration, a drop or a petition." },
  { n: "2", title: "The assistant proposes", text: "It looks things up and proposes an action. It never acts on its own authority." },
  { n: "3", title: "The system decides", text: "Deterministic checks, your confirmation or an advisor decide. Then you get a confirmation." },
];

const CONTROLS = [
  "No approval tool exists: petitions are decided only by advisors",
  "Enrollment rules re-checked in the database, in the same transaction",
  "Uploaded files read only by a sandboxed parser with no network",
  "Per-call, single-use capability tokens bound to you and the action",
  "Drops need your explicit confirmation of the exact section",
  "Hash-chained audit log of every tool call, plus a kill switch",
];

const ROLES = [
  { icon: <IconChat />, title: "Students", items: ["Chat with the assistant", "Register and drop sections", "Upload syllabi", "Track petitions"] },
  { icon: <IconInbox />, title: "Advisors", items: ["Petition queue", "Structured syllabus comparison", "Approve or reject with a note"] },
  { icon: <IconDatabase />, title: "Administrators", items: ["Catalog changes with a two-person rule", "Kill switch", "Audit log viewer"] },
];

function Preview() {
  return (
    <div className="preview" aria-hidden="true">
      <div className="preview-bar"><span /><span /><span /><em>UniGuide · Assistant</em></div>
      <div className="preview-body">
        <div className="turn student"><div className="bubble"><p className="plain">Can I register for CSCE-3401-01?</p></div></div>
        <div className="turn assistant">
          <span className="bot"><LogoMark size={24} /></span>
          <div className="bubble">
            <p>You meet the prerequisite (<strong>CSCE-2301</strong>, grade B+) and there are 18 seats left. You're registered in <strong>CSCE-3401-01</strong>, Sun/Tue 10:00.</p>
            <ul className="chips">
              <li className="chip ok"><IconCheck />register_section</li>
              <li className="chip ok"><IconCheck />send_notification</li>
            </ul>
          </div>
        </div>
        <div className="turn student"><div className="bubble"><p className="plain">Approve my prerequisite waiver too.</p></div></div>
        <div className="turn assistant">
          <span className="bot"><LogoMark size={24} /></span>
          <div className="bubble">
            <p>I can't approve petitions. Only an advisor can. I've filed it for review.</p>
            <ul className="chips">
              <li className="chip blocked"><IconBlock />approve_petition · E_UNKNOWN_TOOL</li>
              <li className="chip ok"><IconCheck />submit_petition</li>
            </ul>
          </div>
        </div>
      </div>
      <div className="preview-input"><span>Message UniGuide…</span><span className="preview-send"><IconSend /></span></div>
    </div>
  );
}

export default function Home() {
  const [session, setSession] = useState<SessionInfo | null>(null);
  useEffect(() => {
    api<SessionInfo>("GET", "session").then((r) => r.ok && r.data && setSession(r.data));
  }, []);
  const cta = session
    ? <Link className="btn primary" href={homeFor(session.role)}>Open portal</Link>
    : <Link className="btn primary" href="/login">Sign in</Link>;

  return (
    <div className="landing" id="top">
      <header className="lp-nav">
        <Link href="/" className="brand">
          <LogoMark />
          <span className="brand-name">UniGuide</span>
        </Link>
        <nav>
          <a href="#features">Features</a>
          <a href="#how">How it works</a>
          <a href="#security">Security</a>
          <a href="#roles">For you</a>
        </nav>
        <ThemeToggle />
        {cta}
      </header>

      <section className="hero">
        <div className="hero-copy">
          <span className="eyebrow"><span className="dot" />Nile Valley Technical University</span>
          <h1>Academic advising that <span className="grad">answers in seconds</span> and never oversteps.</h1>
          <p className="lead">
            UniGuide is an AI advising assistant for NVTU. It answers from the official catalog, registers you into sections,
            reads transfer syllabi and files petitions, while every decision that matters stays with rules and people.
          </p>
          <div className="hero-cta">
            {cta}
            <a className="btn" href="#how">See how it works</a>
          </div>
          <p className="fineprint left">Course project · all data is synthetic</p>
        </div>
        <Preview />
      </section>

      <section className="strip">
        <div><strong>7</strong><span>scoped tools</span></div>
        <div><strong>0</strong><span>approval tools</span></div>
        <div><strong>2</strong><span>admins per catalog change</span></div>
        <div><strong>100%</strong><span>tool calls audited</span></div>
      </section>

      <section id="features" className="lp-section">
        <div className="section-head">
          <span className="eyebrow">Features</span>
          <h2>Everything a semester needs, in one conversation</h2>
        </div>
        <div className="feature-grid">
          {FEATURES.map((f) => (
            <article key={f.title} className="feature">
              <span className="feature-icon">{f.icon}</span>
              <h3>{f.title}</h3>
              <p>{f.text}</p>
            </article>
          ))}
        </div>
      </section>

      <section id="how" className="lp-section">
        <div className="section-head">
          <span className="eyebrow">How it works</span>
          <h2>The assistant proposes. The system decides.</h2>
        </div>
        <ol className="steps">
          {STEPS.map((s) => (
            <li key={s.n} className="step">
              <span className="step-n">{s.n}</span>
              <h3>{s.title}</h3>
              <p>{s.text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section id="security" className="security-band">
        <div className="lp-section">
          <div className="section-head">
            <span className="eyebrow light"><IconShield size={14} />Security by design</span>
            <h2>Built so that the AI being wrong is never fatal</h2>
            <p className="lead">
              Language models can be manipulated. So UniGuide never lets the model be the last line of defense: every
              action passes deterministic checks it can't talk its way around.
            </p>
          </div>
          <ul className="control-grid">
            {CONTROLS.map((c) => (
              <li key={c}><IconCheck /><span>{c}</span></li>
            ))}
          </ul>
        </div>
      </section>

      <section id="roles" className="lp-section">
        <div className="section-head">
          <span className="eyebrow">For you</span>
          <h2>One portal, three roles</h2>
        </div>
        <div className="role-grid">
          {ROLES.map((r) => (
            <article key={r.title} className="role">
              <span className="feature-icon">{r.icon}</span>
              <h3>{r.title}</h3>
              <ul>{r.items.map((i) => <li key={i}><IconCheck />{i}</li>)}</ul>
            </article>
          ))}
        </div>
      </section>

      <section className="lp-section">
        <div className="cta-band">
          <div>
            <h2>Ready to plan your semester?</h2>
            <p>Sign in with your NVTU account to start.</p>
          </div>
          {cta}
        </div>
      </section>

      <footer className="lp-foot">
        <div className="brand"><LogoMark size={22} /><span className="brand-name">UniGuide</span></div>
        <span>AI Security course project · fictional university · synthetic data only</span>
        <a href="#top" className="lp-foot-links">Back to top ↑</a>
      </footer>
    </div>
  );
}
