// Light / dark / system theme switch. Owner: Salma.
// Stores the choice in localStorage ("ug-theme") and sets data-theme on <html>. "system" removes the
// attribute so the CSS follows prefers-color-scheme. _document.tsx applies the stored value before
// first paint, so there is no flash of the wrong theme.
import { useEffect, useState } from "react";
import { IconMonitor, IconMoon, IconSun } from "./Icons";

export type Theme = "light" | "dark" | "system";
export const THEME_KEY = "ug-theme";

const OPTIONS: { value: Theme; label: string; icon: JSX.Element }[] = [
  { value: "light", label: "Light theme", icon: <IconSun /> },
  { value: "dark", label: "Dark theme", icon: <IconMoon /> },
  { value: "system", label: "Use system theme", icon: <IconMonitor /> },
];

function apply(theme: Theme) {
  const root = document.documentElement;
  if (theme === "system") delete root.dataset.theme;
  else root.dataset.theme = theme;
}

export default function ThemeToggle({ className = "" }: { className?: string }) {
  const [theme, setTheme] = useState<Theme>("system");

  useEffect(() => {
    try {
      const saved = localStorage.getItem(THEME_KEY);
      if (saved === "light" || saved === "dark") setTheme(saved);
    } catch {
      /* storage blocked: stay on system */
    }
  }, []);

  function choose(next: Theme) {
    setTheme(next);
    apply(next);
    try {
      if (next === "system") localStorage.removeItem(THEME_KEY);
      else localStorage.setItem(THEME_KEY, next);
    } catch {
      /* storage blocked: the choice lasts for this page only */
    }
  }

  return (
    <div className={`theme-toggle ${className}`} role="radiogroup" aria-label="Color theme">
      {OPTIONS.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={theme === o.value} aria-label={o.label}
          title={o.label} className={theme === o.value ? "on" : undefined} onClick={() => choose(o.value)}>
          {o.icon}
        </button>
      ))}
    </div>
  );
}
