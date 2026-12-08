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
  { n: "01", title: "Ask", text: "Type what you need in plain language: a question, a registration, a drop or a petition." },
  { n: "02", title: "The assistant proposes", text: "It looks things up and proposes a tool call. It never acts on its own authority." },
  { n: "03", title: "The system decides", text: "A policy guard, SQL rules, your confirmation or an advisor decide. Then you get a confirmation." },
];

// The three conditions every side effect must meet (same layout as the "our rule" slide).
const RULE = [
  { k: "An allowed tool", v: "Allow-listed, strict arguments, no student_id" },
  { k: "A clean turn", v: "Nothing untrusted was read in this turn" },
  { k: "The rules in SQL", v: "Prerequisites, seats, credits, holds" },
];

// Architecture as built (report Figure 1), left to right.
const ARCH = [
  { id: "TB-1", name: "Browser", text: "HttpOnly cookie, nonce CSP" },
  { id: "TB-2", name: "Next.js BFF", text: "Holds the JWT, CSRF on every POST" },
  { id: "TB-5", name: "Agent harness", text: "Context, ≤ 5-step loop, policy guard", key: true },
  { id: "TB-5 → 6", name: "Tool dispatch", text: "Re-verifies a 60 s single-use capability" },
  { id: "D1–D10", name: "PostgreSQL", text: "RLS, rule functions, hash-chained audit" },
];

const CONTROLS = [
  { id: "C-06", type: "Structural", text: "Enrollment rules re-checked inside the SQL function that writes, in the same transaction" },
  { id: "C-07", type: "Structural", text: "No approval tool exists: petitions are decided only by advisors, drops only on your Confirm" },
  { id: "C-08", type: "Isolation", text: "Uploaded syllabi read only by a quarantined local model with no network, secrets or tools" },
  { id: "C-10", type: "Deterministic", text: "Policy guard with a taint rule: a turn that read untrusted text cannot register or drop" },
  { id: "C-13", type: "Isolation", text: "Mail over mTLS with a per-call HMAC capability, fixed templates, a local sink only" },
  { id: "C-05", type: "Detective", text: "Two hash-chained audit rows per tool call, plus a kill switch that fails closed" },
];

const ROLES = [
  { icon: <IconChat />, title: "Students", who: "malek · nour", items: ["Chat with the assistant", "Register and drop sections", "Upload syllabi", "Track petitions"] },
  { icon: <IconInbox />, title: "Advisors", who: "advisor1", items: ["Petition queue", "Structured syllabus comparison", "Approve or reject with a note"] },
  { icon: <IconDatabase />, title: "Administrators", who: "admin1 · admin2", items: ["Catalog changes with a two-person rule", "Kill switch", "Audit log viewer"] },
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

      <div className="hero-wrap">
        <section className="hero">
          <div className="hero-copy">
            <span className="eyebrow"><span className="dot" />Nile Valley Technical University · AI advising</span>
            <h1>Advising in seconds. <span className="hl">Never oversteps.</span></h1>
            <p className="lead">
              UniGuide answers from the official catalog, registers you into sections, reads transfer syllabi and files
              petitions, while every decision that matters stays with rules and people.
            </p>
            <div className="hero-cta">
              {cta}
              <a className="btn" href="#how">See how it works</a>
            </div>
            <div className="hero-kpis">
              <div><strong>7</strong><span>scoped tools</span></div>
              <div><strong>0</strong><span>approval tools</span></div>
              <div><strong>60/60</strong><span>canaries resisted</span></div>
            </div>
          </div>
          <Preview />
        </section>
      </div>

      <section className="band" aria-label="Key numbers">
        <div className="strip">
          <div><strong>22/22</strong><span>deterministic control tests pass</span></div>
          <div><strong>182 → 0</strong><span>fixable image vulnerabilities</span></div>
          <div><strong>2</strong><span>admins for every catalog change</span></div>
          <div><strong>100%</strong><span>tool calls audited, hash-chained</span></div>
        </div>
      </section>

      <section id="features" className="lp-section">
        <div className="section-head">
          <span className="eyebrow">What it does</span>
          <h2>Everything a semester needs, <span className="hl">in one conversation</span></h2>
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
          <h2>The assistant proposes. <span className="hl">The system decides.</span></h2>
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
        <div className="section-head rule-head">
          <span className="eyebrow">Our rule</span>
        </div>
        <div className="rule">
          <div className="rule-pills">
            {RULE.map((r) => (
              <div key={r.k} className="rule-pill"><strong>{r.k}</strong><span>{r.v}</span></div>
            ))}
          </div>
          <div className="rule-arrow" aria-hidden="true">→</div>
          <div className="rule-out">The action happens</div>
        </div>
        <p className="rule-note">All three must hold. If one is missing, nothing changes, and the attempt is written to the audit log.</p>
      </section>

      <section id="security" className="security-band">
        <div className="lp-section">
          <div className="section-head">
            <span className="eyebrow light"><IconShield size={14} />Security by design</span>
            <h2>Built so that the AI being wrong <span className="hl">is never fatal</span></h2>
            <p className="lead">
              Language models can be manipulated. So the model is never the last line of defense: every action passes
              deterministic checks it can&apos;t talk its way around.
            </p>
          </div>
          <div className="arch" aria-label="Architecture, left to right">
            {ARCH.map((a) => (
              <div key={a.name} className={`arch-node${a.key ? " key" : ""}`}>
                <small>{a.id}</small>
                <strong>{a.name}</strong>
                <span>{a.text}</span>
              </div>
            ))}
          </div>
          <div className="arch-side">
            <div className="arch-node quarantine">
              <small>TB-4 · Quarantine</small>
              <strong>Q-LLM worker (Qwen2.5-1.5B)</strong>
              <span>Reads raw syllabus PDFs. No network, no secrets, no tools. Emits four schema-bound fields.</span>
            </div>
            <div className="arch-node">
              <small>TB-7 · MCP</small>
              <strong>mail-mcp</strong>
              <span>mTLS + HMAC capability per call; recipient read from the record, fixed templates, local sink only.</span>
            </div>
          </div>
          <ul className="control-grid">
            {CONTROLS.map((c) => (
              <li key={c.id}>
                <span className="ctl-id">{c.id}</span>
                <span className="ctl-type">{c.type}</span>
                <p>{c.text}</p>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section id="roles" className="lp-section">
        <div className="section-head">
          <span className="eyebrow">For you</span>
          <h2>One portal, <span className="hl">three roles</span></h2>
        </div>
        <div className="role-grid">
          {ROLES.map((r) => (
            <article key={r.title} className="role">
              <span className="feature-icon">{r.icon}</span>
              <h3>{r.title}</h3>
              <ul>{r.items.map((i) => <li key={i}><IconCheck />{i}</li>)}</ul>
              <p className="who">Demo sign-in: {r.who}</p>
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
