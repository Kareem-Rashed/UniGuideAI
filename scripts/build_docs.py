"""Builds the M2 slide deck and the Final Security Report as PDFs. Owner: Salma.

  python scripts/build_docs.py slides   # docs/slides/uniguide-m2.html  -> docs/slides/UniGuide-AI-M2-slides.pdf
  python scripts/build_docs.py report   # docs/report/final-security-report.md -> docs/report/UniGuide-AI-Final-Security-Report.html + .pdf
  python scripts/build_docs.py all

Standard library only (no new dependency, .cursorrules rule 2). The PDF is printed by a locally installed Edge or
Chrome in headless mode; set BROWSER=<path> if neither is found. The report's Markdown subset (headings, tables,
lists, quotes, code, bold/italic, links) is converted here; the two Mermaid figures are replaced by drawn figures.
Styling matches the portal (frontend/styles/globals.css) and the slides.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLIDES_HTML = ROOT / "docs/slides/uniguide-m2.html"
SLIDES_PDF = ROOT / "docs/slides/UniGuide-AI-M2-slides.pdf"
REPORT_MD = ROOT / "docs/report/final-security-report.md"
REPORT_HTML = ROOT / "docs/report/UniGuide-AI-Final-Security-Report.html"
REPORT_PDF = ROOT / "docs/report/UniGuide-AI-Final-Security-Report.pdf"
REPORT_TEMPLATE = ROOT / "docs/report/report-template.html"

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "chromium", "chromium-browser", "msedge",
]


def browser() -> str:
    if os.environ.get("BROWSER"):
        return os.environ["BROWSER"]
    for b in BROWSERS:
        if Path(b).exists() or shutil.which(b):
            return b
    sys.exit("No Edge/Chrome found; set BROWSER=<path>")


def print_pdf(src: Path, out: Path) -> None:
    tmp = ROOT / ".pdf-profile"
    subprocess.run(
        [browser(), "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={tmp}",
         "--no-pdf-header-footer", "--virtual-time-budget=8000", f"--print-to-pdf={out}", src.resolve().as_uri()],
        check=True, capture_output=True, timeout=180,
    )
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")


# --------------------------------------------------------------------------- Markdown subset -> HTML

def inline(text: str) -> str:
    """Escape, then apply code spans, links, bold and italic. Code spans are protected from the other rules."""
    codes: list[str] = []

    def keep(m: re.Match[str]) -> str:
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`]+)`", keep, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"(?<![\"'>])(https?://[^\s<)]+)", r'<a href="\1">\1</a>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])", r"<em>\1</em>", text)
    text = re.sub(r"\[TEAM(?::[^\]]*)?\]", lambda m: f'<span class="team">{m.group(0)}</span>', text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"<[^>]+>", "", text).lower()).strip("-")


def table(rows: list[str]) -> str:
    def cells(r: str) -> list[str]:
        r = r.strip()
        if r.startswith("|"):
            r = r[1:]
        if r.endswith("|"):
            r = r[:-1]
        return [c.strip() for c in re.split(r"(?<!\\)\|", r)]

    head, body = cells(rows[0]), [cells(r) for r in rows[2:]]
    out = ["<table><thead><tr>", *(f"<th>{inline(c)}</th>" for c in head), "</tr></thead><tbody>"]
    for r in body:
        out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def md_to_html(md: str, figures: dict[str, str]) -> tuple[str, list[tuple[int, str, str]]]:
    lines = md.splitlines()
    out: list[str] = []
    toc: list[tuple[int, str, str]] = []
    i = 0
    fig = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            lang = line[3:].strip()
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            if lang == "mermaid":
                fig += 1
                out.append(figures.get(f"figure{fig}", ""))
            else:
                out.append(f"<pre><code>{html.escape(chr(10).join(block))}</code></pre>")
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            level, text = len(m.group(1)), m.group(2)
            owner = ""
            mo = re.search(r"\s*\*\(owners?:?\s*(.*?)\)\*\s*$", text)
            if mo:
                owner, text = mo.group(1), text[: mo.start()]
            anchor = slug(text)
            if level in (2, 3):
                toc.append((level, anchor, text))
            own = f'<span class="owner">{inline(owner)}</span>' if owner else ""
            if level == 2 and re.match(r"\d+\.", text):
                num, rest = text.split(" ", 1)
                out.append(f'<h2 id="{anchor}"><span class="num">{num.rstrip(".").zfill(2)}</span>{inline(rest)}{own}</h2>')
            else:
                out.append(f'<h{level} id="{anchor}">{inline(text)}{own}</h{level}>')
            i += 1
            continue
        if line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i])
                i += 1
            out.append(table(rows))
            continue
        if line.startswith(">"):
            quote = []
            while i < len(lines) and lines[i].startswith(">"):
                quote.append(lines[i][1:].strip())
                i += 1
            out.append(f'<blockquote>{inline(" ".join(quote))}</blockquote>')
            continue
        if re.match(r"^\s*([-*]|\d+\.)\s+", line):
            out.append(list_block(lines, i))
            i = list_end(lines, i)
            continue
        if line.strip() == "---":
            i += 1
            continue
        if not line.strip():
            i += 1
            continue
        para = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#|\||>|```|\s*([-*]|\d+\.)\s)", lines[i]):
            para.append(lines[i])
            i += 1
        out.append(f"<p>{inline(' '.join(p.strip() for p in para))}</p>")
    return "\n".join(out), toc


def list_end(lines: list[str], i: int) -> int:
    while i < len(lines) and (re.match(r"^\s*([-*]|\d+\.)\s+", lines[i]) or (lines[i].startswith("  ") and lines[i].strip())):
        i += 1
    return i


def list_block(lines: list[str], i: int) -> str:
    """Nested lists by indentation (2+ spaces per level); continuation lines join the previous item."""
    items: list[tuple[int, bool, str]] = []
    for line in lines[i:list_end(lines, i)]:
        m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", line)
        if m:
            items.append((len(m.group(1)) // 2, m.group(2)[0].isdigit(), m.group(3)))
        elif items:
            d, o, t = items[-1]
            items[-1] = (d, o, t + " " + line.strip())
    out: list[str] = []
    stack: list[tuple[int, str]] = []
    for depth, ordered, text in items:
        tag = "ol" if ordered else "ul"
        while stack and stack[-1][0] > depth:
            out.append(f"</li></{stack.pop()[1]}>")
        if stack and stack[-1][0] == depth:
            out.append("</li>")
        else:
            out.append(f"<{tag}>")
            stack.append((depth, tag))
        out.append(f"<li>{inline(text)}")
    while stack:
        out.append(f"</li></{stack.pop()[1]}>")
    return "".join(out)


def build_report() -> None:
    md = REPORT_MD.read_text(encoding="utf-8")
    template = REPORT_TEMPLATE.read_text(encoding="utf-8")
    figures = dict(re.findall(r"<!--FIGURE:(\w+)-->(.*?)<!--/FIGURE-->", template, re.S))
    body_md = md.split("## Contents", 1)
    front_md = body_md[0]
    rest = body_md[1].split("\n## 1.", 1)[1] if len(body_md) > 1 else md
    front, _ = md_to_html(front_md.split("\n", 3)[3] if front_md.count("\n") > 3 else "", {})
    body, toc = md_to_html("## 1." + rest, figures)
    toc_html = "".join(
        f'<li class="l{lvl}"><a href="#{a}">{inline(t)}</a></li>' for lvl, a, t in toc
    )
    page = (template.replace("{{FRONT}}", front).replace("{{TOC}}", toc_html).replace("{{BODY}}", body))
    page = re.sub(r"<!--FIGURE:\w+-->.*?<!--/FIGURE-->", "", page, flags=re.S)
    REPORT_HTML.write_text(page, encoding="utf-8", newline="\n")
    print(f"wrote {REPORT_HTML.relative_to(ROOT)}")
    print_pdf(REPORT_HTML, REPORT_PDF)


def main() -> None:
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("slides", "all"):
        print_pdf(SLIDES_HTML, SLIDES_PDF)
    if what in ("report", "all"):
        build_report()


if __name__ == "__main__":
    main()
