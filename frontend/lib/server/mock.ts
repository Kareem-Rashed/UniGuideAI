// Mock backend for BACKEND_MODE=mock (plan.md: "build against mocks first"). Owner: Salma.
// Synthetic data only (brief §3.1). Nothing here is reachable when BACKEND_MODE=live.
import type { LoginResult } from "./backend";

const USERS: Record<string, Omit<LoginResult, "jwt">> = {
  malek: { role: "student", user: "Malek (2026001)" },
  nour: { role: "student", user: "Nour (2026002)" },
  advisor1: { role: "advisor", user: "Advisor 1" },
  admin1: { role: "admin", user: "Admin 1" },
  admin2: { role: "admin", user: "Admin 2" },
};

export function mockLogin(username: string): LoginResult | null {
  const u = USERS[username];
  return u ? { ...u, jwt: `mock.${username}` } : null;
}
