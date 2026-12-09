// App shell: sidebar navigation by role, page header, content. Owner: Salma.
import Link from "next/link";
import { useRouter } from "next/router";
import type { ReactNode } from "react";
import type { SessionInfo } from "@/lib/api-types";
import { api } from "@/lib/client";
import {
  IconBook, IconChat, IconDatabase, IconInbox, IconList, IconLogout, IconPower, IconUpload, LogoMark,
} from "./Icons";
import ThemeToggle from "./ThemeToggle";

const NAV: Record<SessionInfo["role"], { href: string; label: string; icon: ReactNode }[]> = {
  student: [
    { href: "/chat", label: "Assistant", icon: <IconChat /> },
    { href: "/record", label: "My record", icon: <IconBook /> },
    { href: "/uploads", label: "Syllabus uploads", icon: <IconUpload /> },
    { href: "/petitions", label: "My petitions", icon: <IconInbox /> },
  ],
  advisor: [{ href: "/advisor", label: "Petition queue", icon: <IconInbox /> }],
  admin: [
    { href: "/admin", label: "Catalog", icon: <IconDatabase /> },
    { href: "/admin/kill-switch", label: "Kill switch", icon: <IconPower /> },
    { href: "/admin/audit", label: "Audit log", icon: <IconList /> },
  ],
};

const AREA: Record<SessionInfo["role"], string> = { student: "Student", advisor: "Advisor", admin: "Administration" };

function initials(name: string) {
  return name.replace(/\(.*\)/, "").trim().split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
}

interface Props {
  session: SessionInfo | null;
  title: string;
  /** Small uppercase label above the title (the slide "kicker"). Defaults to the role's area. */
  kicker?: string;
  subtitle?: string;
  actions?: ReactNode;
  variant?: "default" | "chat";
  children: ReactNode;
}

export default function Layout({ session, title, kicker, subtitle, actions, variant = "default", children }: Props) {
  const router = useRouter();
  const area = session ? AREA[session.role] : "";
  async function logout() {
    if (session) await api("DELETE", "session", session.csrf);
    void router.replace("/login");
  }
  return (
    <div className="app">
      <aside className="sidebar">
        <Link href="/" className="brand" title="UniGuide home">
          <LogoMark />
          <div>
            <div className="brand-name">UniGuide</div>
            <div className="brand-sub">NVTU advising</div>
          </div>
        </Link>
        {session && (
          <nav className="nav" aria-label="Main">
            <div className="nav-label">{area}</div>
            {NAV[session.role].map((n) => (
              <Link key={n.href} href={n.href} className={`nav-item${router.pathname === n.href ? " active" : ""}`}>
                {n.icon}
                <span>{n.label}</span>
              </Link>
            ))}
          </nav>
        )}
        <div className="sidebar-foot">
          <ThemeToggle className="wide" />
          {session && (
            <div className="user">
              <span className="avatar">{initials(session.user)}</span>
              <span className="user-meta">
                <span className="user-name">{session.user}</span>
                <span className="user-role">{session.role}</span>
              </span>
              <button type="button" className="icon-btn" onClick={logout} aria-label="Sign out" title="Sign out">
                <IconLogout />
              </button>
            </div>
          )}
          <p className="synthetic">Synthetic data only</p>
        </div>
      </aside>
      <div className={`main ${variant}`}>
        <header className="pagehead">
          <div>
            <span className="kicker">{kicker ?? (area ? `${area} · UniGuide` : "UniGuide")}</span>
            <h1>{title}</h1>
            {subtitle && <p className="subtitle">{subtitle}</p>}
          </div>
          {actions && <div className="pagehead-actions">{actions}</div>}
        </header>
        <main className="page">
          {session ? children : <div className="skeleton"><span /><span /><span /></div>}
        </main>
      </div>
    </div>
  );
}
