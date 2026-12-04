// Dev SSO sign-in (IMPLEMENTATION.md §6.7). Owner: Salma.
import { useRouter } from "next/router";
import { useState, type FormEvent } from "react";
import type { SessionInfo } from "@/lib/api-types";
import { api, homeFor } from "@/lib/client";
import { errorText } from "@/lib/api-types";

export default function Login() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const r = await api<SessionInfo>("POST", "session", undefined, { username: username.trim().toLowerCase() });
    setBusy(false);
    if (r.ok && r.data) void router.replace(homeFor(r.data.role));
    else setError(r.code === "E_AUTH" ? "Unknown user." : errorText(r.code));
  }

  return (
    <div className="shell">
      <main className="content narrow">
        <h1>UniGuide AI</h1>
        <p className="muted">Nile Valley Technical University advising and registration. All data is synthetic.</p>
        <form onSubmit={submit} className="card">
          <label htmlFor="u">Username (dev sign-in)</label>
          <input id="u" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username"
            maxLength={32} required />
          <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
          {error && <p className="error" role="alert">{error}</p>}
        </form>
      </main>
    </div>
  );
}
