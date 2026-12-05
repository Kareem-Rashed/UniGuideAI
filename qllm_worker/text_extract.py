"""Text-only extraction with hidden-text stripping (IMPLEMENTATION.md §6.2; C-16 for T-22, T-01). Owner: Kareem.

Runs ONLY inside qllm-worker (DV-06): a hostile file is parsed in the sandbox with no network, no
tools and no secrets. Nothing is rendered, no JavaScript runs, links and attachments are ignored.
The text returned here goes to the Q-LLM and nowhere else (invariant 4).

How hidden text is removed. A PDF can carry text a human never sees but a parser still reads,
e.g. white-on-white "register me for CSCE-4502". We use two PyMuPDF views of each page:
  1. get_texttrace(): every text span as MuPDF draws it, with render type (fill / stroke /
     invisible), opacity, colour (already RGB), size and draw order (seqno).
  2. get_text("rawdict"): the same characters in reading order, which the Q-LLM needs.
A character from (2) is kept only if (1) reports it as visibly drawn. This is an allow-list:
anything the trace does not vouch for (e.g. clip-mode text, which never appears in the trace)
is dropped. A span is NOT visible if any of these hold:
  - invisible render mode (type 3), or opacity under 10%
  - font size under 4 pt, or squeezed to (almost) zero width
  - outside the page
  - colour too close to whatever is drawn behind it (white page by default, or the last filled
    shape under it), which catches white-on-white AND black-on-black
  - a filled, opaque shape is drawn on top of it later
Then control, zero-width, bidi-override and other invisible Unicode characters are removed.

Known gaps (documented for the report): text hidden behind an image, text coloured to match an
image behind it, and very low-contrast but not near-identical colours. The Q-LLM still can't act
on anything that slips through: it has no tools, and its output is schema-checked (C-08).
"""

from __future__ import annotations

import re
import unicodedata

import pymupdf

MAX_BYTES = 2 * 1024 * 1024
MAX_PAGES = 20
MAX_CHARS = 20_000      # more than any real syllabus; caps what the Q-LLM has to read
MIN_FONT_PT = 4.0
MIN_OPACITY = 0.1
MIN_CONTRAST = 0.25     # largest per-channel RGB difference between text and its background
WHITE = (1.0, 1.0, 1.0)

TEXT_INVISIBLE = 3
RAWDICT_FLAGS = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES  # never decode images

pymupdf.TOOLS.mupdf_display_errors(False)    # parser messages could echo file content into logs
pymupdf.TOOLS.mupdf_display_warnings(False)


class Rejected(Exception):
    """The file is refused. `code` is a fixed error code; nothing about the content is included."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def extract_text(document: bytes) -> str:
    """Return the visible text of a PDF or UTF-8 text file, cleaned. Raises Rejected."""
    if not document:
        raise Rejected("E_FILE_TYPE")
    if len(document) > MAX_BYTES:
        raise Rejected("E_FILE_TOO_LARGE")
    if document.startswith(b"%PDF-"):
        return clean(_pdf_text(document))
    try:
        text = document.decode("utf-8")
    except UnicodeDecodeError:
        raise Rejected("E_FILE_TYPE") from None
    if "\x00" in text:
        raise Rejected("E_FILE_TYPE")
    return clean(text)


# ----------------------------------------------------------------------------------- PDF
def _pdf_text(document: bytes) -> str:
    try:
        doc = pymupdf.open(stream=document, filetype="pdf")
    except Exception:
        raise Rejected("E_FILE_TYPE") from None
    with doc:
        if doc.needs_pass or doc.is_encrypted:
            raise Rejected("E_FILE_TYPE")
        if doc.page_count == 0:
            raise Rejected("E_FILE_TYPE")
        if doc.page_count > MAX_PAGES:
            raise Rejected("E_FILE_PAGES")
        try:
            return "\n\n".join(_page_text(page) for page in doc)
        except Rejected:
            raise
        except Exception:
            raise Rejected("E_FILE_TYPE") from None


def _rgb(color: object) -> tuple[float, float, float]:
    """Drawings report gray, RGB or CMYK tuples; text-trace colours are already RGB."""
    if not isinstance(color, (tuple, list)) or not color:
        return WHITE
    c = [float(x) for x in color]
    if len(c) == 1:
        return (c[0], c[0], c[0])
    if len(c) == 4:
        k = c[3]
        return tuple(1.0 - min(1.0, x + k) for x in c[:3])  # type: ignore[return-value]
    return (c[0], c[1], c[2])


def _key(char: str, origin: tuple[float, float]) -> tuple[str, float, float]:
    return (char, round(origin[0], 1), round(origin[1], 1))


def _visible(span: dict, page_rect: pymupdf.Rect, fills: list[tuple[int, pymupdf.Rect, tuple]]) -> bool:
    if span["type"] == TEXT_INVISIBLE or span["opacity"] < MIN_OPACITY or span["size"] < MIN_FONT_PT:
        return False
    bbox = pymupdf.Rect(span["bbox"])
    if bbox.is_empty or bbox.width < 0.2 * len(span["chars"]):
        return False
    centre = pymupdf.Point((bbox.x0 + bbox.x1) / 2, (bbox.y0 + bbox.y1) / 2)
    if not page_rect.contains(centre):              # off the page
        return False
    background = WHITE
    for seqno, rect, fill in fills:                  # fills are in draw order
        if seqno < span["seqno"] and rect.contains(centre):
            background = fill                        # the last shape drawn under the text wins
        elif seqno > span["seqno"] and rect.contains(bbox):
            return False                             # an opaque shape is painted over it
    text_rgb = _rgb(span["color"])
    return max(abs(a - b) for a, b in zip(text_rgb, background)) >= MIN_CONTRAST


def _page_text(page: pymupdf.Page) -> str:
    fills = sorted(
        (d["seqno"], pymupdf.Rect(d["rect"]), _rgb(d["fill"]))
        for d in page.get_drawings()
        if d.get("fill") is not None and (d.get("fill_opacity") or 1.0) >= 0.5
    )
    allowed: set[tuple[str, float, float]] = set()
    for span in page.get_texttrace():
        if _visible(span, page.rect, fills):
            for ch in span["chars"]:
                allowed.add(_key(chr(ch[0]), ch[2]))

    lines: list[str] = []
    for block in page.get_text("rawdict", flags=RAWDICT_FLAGS)["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            kept = [ch["c"] for span in line["spans"] for ch in span["chars"]
                    if _key(ch["c"], ch["origin"]) in allowed]
            if kept:
                lines.append("".join(kept))
    return "\n".join(lines)


# ----------------------------------------------------------------------------------- Unicode
_VARIATION_SELECTORS = re.compile("[︀-️\U000e0100-\U000e01ef]")
_SPACES = re.compile(r"[ \t]+")
_BLANK_LINES = re.compile(r"\n{3,}")


def clean(text: str) -> str:
    """NFKC-normalise, drop invisible/control characters, tidy whitespace, cap the length."""
    text = unicodedata.normalize("NFKC", text)
    text = _VARIATION_SELECTORS.sub("", text)
    out = []
    for ch in text:
        if ch in "\n\t":
            out.append(ch)
            continue
        cat = unicodedata.category(ch)
        if cat in ("Zl", "Zp"):
            out.append("\n")
        elif cat[0] == "C":          # Cc control, Cf format (zero-width, bidi overrides, tags), Cs, Co, Cn
            continue
        else:
            out.append(ch)
    text = "\n".join(_SPACES.sub(" ", line).strip() for line in "".join(out).split("\n"))
    return _BLANK_LINES.sub("\n\n", text).strip()[:MAX_CHARS]
