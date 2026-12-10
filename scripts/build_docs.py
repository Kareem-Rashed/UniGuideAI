"""Builds the M2 slide deck as a PDF. Owner: Salma.

  python scripts/build_docs.py slides   # docs/sources/slides-draft/uniguide-m2.html -> UniGuide-AI-M2-slides.pdf beside it

Standard library only (no new dependency, .cursorrules rule 2). The PDF is printed by a locally installed Edge or
Chrome in headless mode; set BROWSER=<path> if neither is found. The Final Security Report is maintained directly as
docs/UniGuide-AI-Final-Security-Report.docx and is no longer built from Markdown.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLIDES_HTML = ROOT / "docs/sources/slides-draft/uniguide-m2.html"
SLIDES_PDF = ROOT / "docs/sources/slides-draft/UniGuide-AI-M2-slides.pdf"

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


def main() -> None:
    what = sys.argv[1] if len(sys.argv) > 1 else "slides"
    if what not in ("slides", "all"):
        sys.exit("usage: python scripts/build_docs.py slides")
    print_pdf(SLIDES_HTML, SLIDES_PDF)


if __name__ == "__main__":
    main()
