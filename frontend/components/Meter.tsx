// Small progress bar in the portal style (no inline styles: CSP style-src has no 'unsafe-inline').
// Width comes from the .meter.wNN classes in globals.css, in 10% steps.
export default function Meter({ value, pass = false, inline = false }: { value: number; pass?: boolean; inline?: boolean }) {
  const step = Math.min(100, Math.max(0, Math.round(value * 10) * 10));
  return <span className={`meter w${step}${pass ? " pass" : ""}${inline ? " inline" : ""}`} aria-hidden="true"><span /></span>;
}
