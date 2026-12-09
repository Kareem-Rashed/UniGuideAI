// Inline SVG icons (no icon dependency, nothing loaded from outside 'self'). Stroke style, 20px grid.
import type { ReactNode } from "react";

function Svg({ children, size = 18 }: { children: ReactNode; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {children}
    </svg>
  );
}

export const IconChat = () => <Svg><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z" /></Svg>;
export const IconUpload = () => <Svg><path d="M12 15V4m0 0L8 8m4-4 4 4" /><path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" /></Svg>;
export const IconInbox = () => <Svg><path d="M4 13h4l2 3h4l2-3h4" /><path d="M5.5 5h13L21 13v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-5Z" /></Svg>;
export const IconDatabase = () => <Svg><ellipse cx="12" cy="5.5" rx="7.5" ry="2.5" /><path d="M4.5 5.5v13c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5v-13" /><path d="M4.5 12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5" /></Svg>;
export const IconPower = () => <Svg><path d="M12 3v8" /><path d="M6.3 6.8a8 8 0 1 0 11.4 0" /></Svg>;
export const IconList = () => <Svg><path d="M9 6h11M9 12h11M9 18h11" /><circle cx="4.5" cy="6" r="1" /><circle cx="4.5" cy="12" r="1" /><circle cx="4.5" cy="18" r="1" /></Svg>;
export const IconLogout = () => <Svg size={16}><path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3" /><path d="M10 16l-4-4 4-4M6 12h10" /></Svg>;
export const IconClip = () => <Svg size={17}><path d="m20 11.5-8.2 8.2a5 5 0 0 1-7.1-7.1l8.9-8.9a3.3 3.3 0 0 1 4.7 4.7l-8.9 8.9a1.7 1.7 0 0 1-2.4-2.4l8.2-8.2" /></Svg>;
export const IconSend = () => <Svg size={16}><path d="M5 12h13m0 0-5-5m5 5-5 5" /></Svg>;
export const IconCheck = () => <Svg size={13}><path d="M5 12.5 10 17 19 7" /></Svg>;
export const IconBlock = () => <Svg size={13}><circle cx="12" cy="12" r="8" /><path d="m6.5 6.5 11 11" /></Svg>;
export const IconShield = ({ size = 18 }: { size?: number }) => <Svg size={size}><path d="M12 3 5 6v5c0 4.5 3 8.3 7 10 4-1.7 7-5.5 7-10V6Z" /><path d="m9 12 2 2 4-4" /></Svg>;
export const IconFile = () => <Svg><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z" /><path d="M14 3v5h5" /></Svg>;
export const IconRefresh = () => <Svg size={15}><path d="M20 11a8 8 0 1 0-2.3 5.7" /><path d="M20 4v7h-7" /></Svg>;
export const IconWarn = () => <Svg size={15}><path d="M12 4 2.5 20h19Z" /><path d="M12 10v4M12 17.5v.01" /></Svg>;

export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false" className="logo-mark">
      <rect width="32" height="32" rx="9" className="logo-bg" />
      <path d="M9 10v7a7 7 0 0 0 14 0v-7" fill="none" className="logo-fg" strokeWidth="3" strokeLinecap="round" />
      <circle cx="16" cy="9" r="2" className="logo-dot" />
    </svg>
  );
}
export const IconSun = () => <Svg size={15}><circle cx="12" cy="12" r="4" /><path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4" /></Svg>;
export const IconMoon = () => <Svg size={15}><path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5Z" /></Svg>;
export const IconMonitor = () => <Svg size={15}><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" /></Svg>;
export const IconBook = () => <Svg><path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2Z" /><path d="M4 19V5" /><path d="M9 7h6" /></Svg>;