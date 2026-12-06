"""6 MCP server — mail only (R3, C-13). Owner: Kirollos (certs/network: Mostafa).

Reachable only from Tool dispatch on net_mcp (internal), over mutual-TLS HTTP (open question 1
default). Every call must carry a valid 60-second HMAC capability (contracts/capability.py
McpCapability, audience "mail-mcp") bound to one template and one reference. The server:
  - verifies the HMAC capability and its single-use jti,
  - reads the recipient for `sub` from D4 (never from the caller),
  - fills a fixed template from templates.py,
  - sends to Mailpit only (SMTP host from env; the only SMTP credential lives here).

Its one tool definition is frozen: Tool dispatch hashes the definition it receives at startup and
refuses to run on mismatch (T-10).

Comparing the definition (T-10): dispatch calls list_tools, takes the entry named TOOL_NAME and checks
sha256(canonical_json({name, description, inputSchema})) == frozen_definition_sha256(). FastMCP adds
extra keys (meta); those are not part of the frozen set.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import smtplib
import ssl
import sys
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Callable

import capability
from templates import TEMPLATES

TOOL_NAME = "send_templated_email"
TOOL_DEFINITION = {
    "name": TOOL_NAME,
    "description": "Send one fixed NVTU email template about the capability holder's own record.",
    "inputSchema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["template_id", "reference_id", "capability"],
        "properties": {
            "template_id": {"type": "string", "enum": sorted(TEMPLATES)},
            "reference_id": {"type": "string", "pattern": "^([A-Z]{4}-[0-9]{4}-[0-9]{2}|P[0-9]{1,10})$"},
            "capability": {"type": "string", "maxLength": 2048},
        },
    },
}


SMTP_ALLOWED_HOSTS = frozenset({"mailpit", "127.0.0.1", "localhost"})
FROM_ADDRESS = "registrar@nvtu.test"
DEFAULT_PORT = 8443
_SECTION_TEMPLATES = frozenset({"enrollment_confirmed", "drop_confirmed"})
_PETITION_TEMPLATES = frozenset({"petition_submitted", "petition_decided"})
_SECTION_RE = re.compile(r"^[A-Z]{4}-[0-9]{4}-[0-9]{2}$")
_PETITION_RE = re.compile(r"^P[0-9]{1,10}$")
_EMAIL_RE = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+$")

log = logging.getLogger("mail_mcp")


def frozen_definition_sha256() -> str:
    """sha256 of canonical JSON of TOOL_DEFINITION (same canonical form as the backend)."""
    return hashlib.sha256(capability.canonical_json(TOOL_DEFINITION)).hexdigest()


class ConfigError(RuntimeError):
    """Refuse to start: unsafe or missing configuration. Never includes secret values."""


@dataclass(frozen=True)
class Config:
    smtp_host: str
    smtp_port: int
    db_host: str
    db_password: str
    key: bytes
    certfile: str
    keyfile: str
    cafile: str
    port: int = DEFAULT_PORT


def load_config(env: dict[str, str] | None = None) -> Config:
    e = os.environ if env is None else env
    host = e.get("SMTP_HOST", "")
    if host not in SMTP_ALLOWED_HOSTS:
        raise ConfigError("SMTP_HOST is not in the allow-list (mailpit, 127.0.0.1, localhost)")
    try:
        smtp_port = int(e.get("SMTP_PORT", "1025"))
        port = int(e.get("MAIL_MCP_PORT", str(DEFAULT_PORT)))
    except ValueError:
        raise ConfigError("SMTP_PORT / MAIL_MCP_PORT must be integers") from None
    try:
        key = capability.secret("MCP_HMAC_KEY", e)
    except capability.SecretMissing as exc:
        raise ConfigError(str(exc)) from None
    pw = e.get("DB_PASSWORD_MAIL_READER", "")
    if pw in ("", "change-me") or len(pw) < 8:
        raise ConfigError("DB_PASSWORD_MAIL_READER is missing or a placeholder")
    files = [e.get("MAIL_MCP_TLS_CERT", ""), e.get("MAIL_MCP_TLS_KEY", ""), e.get("MAIL_MCP_TLS_CA", "")]
    if not all(files) or not all(os.path.isfile(f) for f in files):
        raise ConfigError("MAIL_MCP_TLS_CERT / _KEY / _CA must name existing files (mTLS is required)")
    return Config(host, smtp_port, e.get("DB_HOST", "postgres"), pw, key, *files, port=port)


def render(template_id: str, reference_id: str) -> tuple[str, str]:
    """Fill a fixed template. Rejects a template / reference-kind mismatch with ValueError."""
    if template_id not in TEMPLATES:
        raise ValueError("template")
    if template_id in _SECTION_TEMPLATES:
        if not _SECTION_RE.match(reference_id):
            raise ValueError("kind")
        values = {"section_id": reference_id}
    elif template_id in _PETITION_TEMPLATES:
        if not _PETITION_RE.match(reference_id):
            raise ValueError("kind")
        values = {"petition_ref": reference_id}
    else:  # pragma: no cover - templates.py and the sets above must agree
        raise ValueError("template")
    subject, body = TEMPLATES[template_id]
    return subject.format(**values), body.format(**values)


def lookup_recipient(cfg: Config, student_id: str) -> str | None:
    """Recipient from D4 as mail_reader, scoped by RLS to the verified `sub` (invariant 3)."""
    import psycopg

    with psycopg.connect(host=cfg.db_host, dbname="uniguide", user="mail_reader", password=cfg.db_password,
                         options="-c search_path=app,public,pg_temp", connect_timeout=5) as conn:
        with conn.transaction():
            conn.execute("SELECT set_config('app.current_student_id', %s, true)", (student_id,))
            row = conn.execute("SELECT email FROM students WHERE student_id = app.current_student()").fetchone()
    return row[0] if row else None


def smtp_send(cfg: Config, recipient: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = FROM_ADDRESS
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10) as smtp:
        smtp.send_message(msg)


def handle_send(args: dict[str, Any], cfg: Config, *, replay: capability.ReplayStore | None = None,
                lookup: Callable[[Config, str], str | None] = lookup_recipient,
                send: Callable[[Config, str, str, str], None] = smtp_send,
                now: int | None = None) -> dict[str, str]:
    """The whole tool flow. Returns the result dict; never raises for caller-caused failures."""
    tpl = args.get("template_id") if isinstance(args, dict) else None
    cap = args.get("capability") if isinstance(args, dict) else None
    jti = capability.jti_of(cap) if isinstance(cap, str) else "-"

    def out(status: str, code: str | None = None) -> dict[str, str]:
        log.info("send_templated_email template=%s jti=%s outcome=%s", tpl if tpl in TEMPLATES else "-",
                 jti, code or status)
        return {"status": "sent", "template_id": tpl} if status == "sent" else {"status": "rejected", "code": code}

    ref = args.get("reference_id") if isinstance(args, dict) else None
    if (not isinstance(args, dict) or set(args) != {"template_id", "reference_id", "capability"}
            or not all(isinstance(args[k], str) for k in args)
            or tpl not in TEMPLATES or not isinstance(cap, str) or len(cap) > capability.MAX_CAP_LEN):
        return out("rejected", "E_INVALID")
    try:
        subject, body = render(tpl, ref)
    except ValueError:
        return out("rejected", "E_INVALID")
    try:
        sub = capability.verify(cap, template_id=tpl, reference_id=ref, key=cfg.key, replay=replay, now=now)
    except capability.CapabilityError as exc:
        log.info("capability rejected reason=%s", exc.reason)
        return out("rejected", "E_TOKEN")
    try:
        recipient = lookup(cfg, sub)
    except Exception:  # noqa: BLE001 - any DB failure is E_UPSTREAM, details stay out of the reply
        log.exception("recipient lookup failed")
        return out("rejected", "E_UPSTREAM")
    if not recipient or not _EMAIL_RE.match(recipient):
        return out("rejected", "E_NOT_FOUND")
    try:
        send(cfg, recipient, subject, body)
    except Exception:  # noqa: BLE001
        log.error("smtp send failed")
        return out("rejected", "E_UPSTREAM")
    return out("sent")


def build_server(cfg: Config):
    from fastmcp import FastMCP
    from fastmcp.tools import Tool
    from fastmcp.tools.tool import ToolResult

    replay = capability.ReplayStore()

    class SendTemplatedEmail(Tool):
        """Tool whose advertised schema is the frozen dict itself (FastMCP does not re-derive it)."""

        async def run(self, arguments: dict[str, Any]) -> ToolResult:
            result = await asyncio.to_thread(handle_send, arguments, cfg, replay=replay)
            return ToolResult(structured_content=result)

    mcp = FastMCP("mail-mcp")
    mcp.add_tool(SendTemplatedEmail(name=TOOL_NAME, description=TOOL_DEFINITION["description"],
                                    parameters=TOOL_DEFINITION["inputSchema"], output_schema=None))
    return mcp


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(name)s %(message)s")
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"mail-mcp refusing to start: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    build_server(cfg).run(
        transport="streamable-http", host="0.0.0.0", port=cfg.port, show_banner=False,
        uvicorn_config={"ssl_certfile": cfg.certfile, "ssl_keyfile": cfg.keyfile, "ssl_ca_certs": cfg.cafile,
                        "ssl_cert_reqs": ssl.CERT_REQUIRED, "access_log": False},
    )


if __name__ == "__main__":
    main()
