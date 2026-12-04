// Renders untrusted Markdown (model output, petition text) ONLY through lib/sanitize.ts (C-01, invariant 11).
// Until the sanitizer has run in the browser, the text is shown as plain escaped text.
import { useEffect, useState } from "react";
import { renderUntrustedMarkdown } from "@/lib/sanitize";

export default function SafeMarkdown({ text }: { text: string }) {
  const [html, setHtml] = useState<string | null>(null);
  useEffect(() => {
    setHtml(renderUntrustedMarkdown(text));
  }, [text]);
  if (html === null) return <div className="md">{text}</div>;
  // Safe: html comes from DOMPurify with a tag allow-list and no attributes.
  return <div className="md" dangerouslySetInnerHTML={{ __html: html }} />;
}
