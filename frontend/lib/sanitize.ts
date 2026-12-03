// C-01 (T-03): the ONLY way model output or petition text becomes HTML (invariant 11). Owner: Kareem.
// marked -> DOMPurify with a small tag allow-list and NO attributes at all, so there are no links,
// no images, no event handlers, no style. Runs in the browser only (DOMPurify needs a DOM).
// Everything else renders untrusted text as plain React text nodes (auto-escaped).
import DOMPurify from "dompurify";
import { marked } from "marked";

const ALLOWED_TAGS = ["p", "br", "strong", "em", "ul", "ol", "li", "code", "pre", "blockquote", "h3", "h4", "table", "thead", "tbody", "tr", "th", "td"];

export function renderUntrustedMarkdown(markdown: string): string {
  if (typeof window === "undefined") {
    throw new Error("renderUntrustedMarkdown must run in the browser");
  }
  const html = marked.parse(markdown, { async: false, gfm: true }) as string;
  return DOMPurify.sanitize(html, {
    ALLOWED_TAGS,
    ALLOWED_ATTR: [],
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
    KEEP_CONTENT: true,
    RETURN_TRUSTED_TYPE: false,
  });
}
