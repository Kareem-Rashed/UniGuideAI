// Dev SSO sign-in (IMPLEMENTATION.md §6.7). Owner: Salma.
import Link from "next/link";
import { useRouter } from "next/router";
import { useState, type FormEvent } from "react";
import { IconShield, LogoMark } from "@/components/Icons";
import ThemeToggle from "@/components/ThemeToggle";
import { errorText, type SessionInfo } from "@/lib/api-types";
import { api, homeFor } from "@/lib/client";

// Development sign-in accounts (README). Synthetic users only.
const DEMO = [
  { u: "malek", who: "student" },
  { u: "nour", who: "student" },
  { u: "advisor1", who: "advisor" },
  { u: "admin1", who: "admin" },
  { u: "admin2", who: "admin" },
];

const POINTS = [
  "Answers come from the official NVTU catalog and your own record only.",
  "Registration rules are enforced by the university system, not by the AI.",
  "Petitions are always decided by a human advisor.",
];

export default function Login() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const r = await api<SessionInfo>("POST", "session", undefined, { username: username.trim().toLowerCase(), password });
    setBusy(false);
    if (r.ok && r.data) void router.replace(homeFor(r.data.role));
    else if (r.code === "E_AUTH") setError("Wrong username or password.");
    else if (r.code === "E_RATE_LIMIT") setError("Too many failed attempts. Try again in 5 minutes.");
    else setError(errorText(r.code));
  }

  return (
    <div className="auth">
      <section className="auth-hero">
        <div className="brand">
          <LogoMark size={32} />
          <div>
            <div className="brand-name">UniGuide</div>
            <div className="brand-sub">Nile Valley Technical University</div>
          </div>
        </div>
        <div>
          <span className="kicker on-dark">AI advising · Fall 2026</span>
          <h1>Plan your semester with <span className="hl">an advisor that never sleeps.</span></h1>
          <p>Ask about courses, check prerequisites, register for sections and file petitions, all in one conversation.</p>
          <ul className="auth-points">
            {POINTS.map((p) => (
              <li key={p}><IconShield size={17} /><span>{p}</span></li>
            ))}
          </ul>
        </div>
        <p className="synthetic">Course project · all data is synthetic</p>
      </section>
      <section className="auth-form">
        <ThemeToggle className="corner" />
        <div className="auth-box">
          <span className="kicker">Welcome back</span>
          <h2>Sign in</h2>
          <p className="muted">Use your university account (development sign-in).</p>
          <form onSubmit={submit}>
            <div className="field">
              <label htmlFor="u">Username</label>
              <input id="u" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username"
                maxLength={32} required autoFocus placeholder="e.g. malek" />
            </div>
            <div className="field">
              <label htmlFor="p">Password</label>
              <input id="p" type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password" maxLength={128} required />
            </div>
            <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
            {error && <p className="error" role="alert">{error}</p>}
          </form>
          <div className="demo-users">
            <span className="caption">Demo accounts · synthetic</span>
            <ul>
              {DEMO.map((d) => (
                <li key={d.u}>
                  <button type="button" onClick={() => setUsername(d.u)} title={`Fill in ${d.u} (${d.who})`}>
                    {d.u} <small>{d.who}</small>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <p className="auth-home"><Link href="/">← Back to home</Link></p>
        </div>
      </section>
    </div>
  );
}
