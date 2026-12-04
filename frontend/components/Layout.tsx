// Page frame with role-based navigation. Owner: Salma.
import Link from "next/link";
import { useRouter } from "next/router";
import type { ReactNode } from "react";
import type { SessionInfo } from "@/lib/api-types";
import { api } from "@/lib/client";

const NAV: Record<SessionInfo["role"], { href: string; label: string }[]> = {
  student: [
    { href: "/chat", label: "Assistant" },
    { href: "/uploads", label: "Syllabus uploads" },
    { href: "/petitions", label: "My petitions" },
  ],
  advisor: [{ href: "/advisor", label: "Petition queue" }],
  admin: [
    { href: "/admin", label: "Catalog" },
    { href: "/admin/kill-switch", label: "Kill switch" },
    { href: "/admin/audit", label: "Audit log" },
  ],
};

export default function Layout({ session, title, children }: { session: SessionInfo | null; title: string; children: ReactNode }) {
  const router = useRouter();
  async function logout() {
    if (session) await api("DELETE", "session", session.csrf);
    void router.replace("/login");
  }
  return (
    <div className="shell">
      <header className="top">
        <span className="brand">UniGuide AI</span>
        {session && (
          <nav>
            {NAV[session.role].map((n) => (
              <Link key={n.href} href={n.href} className={router.pathname === n.href ? "active" : undefined}>
                {n.label}
              </Link>
            ))}
          </nav>
        )}
        {session && (
          <span className="who">
            {session.user} · {session.role}
            <button type="button" className="link" onClick={logout}>Sign out</button>
          </span>
        )}
      </header>
      <main className="content">
        <h1>{title}</h1>
        {session ? children : <p className="muted">Loading…</p>}
      </main>
      <footer className="foot">Nile Valley Technical University · all data is synthetic</footer>
    </div>
  );
}
