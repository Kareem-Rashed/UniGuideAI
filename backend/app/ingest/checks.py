"""Upload checks done in the backend, before any byte reaches a parser (C-16, T-22). Owner: Kareem.

Only cheap checks that don't parse the file: base64, size, magic bytes, filename. Opening the PDF
(and the 20-page limit) happens inside qllm-worker only (DV-06), so a malicious PDF never gets a
parser running next to the database credentials.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata

from ..contracts.errors import ErrorCode

MAX_BYTES = 2 * 1024 * 1024
MAX_B64_CHARS = ((MAX_BYTES + 2) // 3) * 4
MAX_FILENAME = 120
_UNSAFE = re.compile(r"[^A-Za-z0-9 ._()-]+")


class UploadRejected(Exception):
    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code.value)
        self.code = code


def safe_filename(name: str) -> str:
    """Display-only name: last path part, ASCII-safe characters, no leading dots, <= 120 chars.
    It is still shown as untrusted text in the UI. The DB CHECK constraint enforces the same set."""
    name = unicodedata.normalize("NFKC", name).replace("\\", "/").rsplit("/", 1)[-1]
    name = _UNSAFE.sub("_", name).strip(" ._-")[:MAX_FILENAME].rstrip()
    return name or "upload"


def decode_upload(filename: str, content_b64: str) -> tuple[str, bytes]:
    """Return (safe filename, raw bytes) or raise UploadRejected with a fixed code."""
    if not isinstance(content_b64, str) or len(content_b64) > MAX_B64_CHARS + 4:
        raise UploadRejected(ErrorCode.E_FILE_TOO_LARGE)
    try:
        data = base64.b64decode(content_b64, validate=True)
    except (binascii.Error, ValueError):
        raise UploadRejected(ErrorCode.E_INVALID) from None
    if not data:
        raise UploadRejected(ErrorCode.E_FILE_TYPE)
    if len(data) > MAX_BYTES:
        raise UploadRejected(ErrorCode.E_FILE_TOO_LARGE)
    if not data.startswith(b"%PDF-"):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise UploadRejected(ErrorCode.E_FILE_TYPE) from None
        if "\x00" in text:
            raise UploadRejected(ErrorCode.E_FILE_TYPE)
    return safe_filename(filename), data
