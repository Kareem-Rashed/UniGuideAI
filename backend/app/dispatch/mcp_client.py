"""Minimal MCP client for mail-mcp over mutual TLS (flow 15; C-13 for T-10, T-15). Owner: Kirollos.

Speaks MCP streamable-HTTP JSON-RPC (initialize -> notifications/initialized -> tools/list ->
tools/call) with the already-locked httpx, so the backend that holds the DB credentials gains no
MCP framework dependency (same reasoning as DV-09; DV-13).

T-10 guard: before the first send, the server's advertised `send_templated_email` definition
({name, description, inputSchema}, canonical JSON) must hash to FROZEN_DEFINITION_SHA256. Any other
definition (a changed description, an extra parameter such as a recipient) and every send fails
closed until a reviewed PR updates the pin. The check repeats on every new MCP session.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import ssl
import threading
from typing import Any

import httpx

from .mail import MailError

log = logging.getLogger("uniguide.mcp")

TOOL_NAME = "send_templated_email"
FROZEN_DEFINITION_SHA256 = "207cd2a9685451dc256041684a84073cc5c992e52a010b65c7d5da255d96700c"
PROTOCOL_VERSION = "2025-06-18"
CODES = {"E_TOKEN", "E_INVALID", "E_NOT_FOUND", "E_UPSTREAM"}


def definition_sha256(tool: dict[str, Any]) -> str:
    frozen = {"name": tool.get("name"), "description": tool.get("description"),
              "inputSchema": tool.get("inputSchema")}
    return hashlib.sha256(json.dumps(frozen, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def _parse_body(resp: httpx.Response) -> dict[str, Any]:
    ctype = resp.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        msg = None
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                msg = json.loads(line[5:].strip())
        if msg is None:
            raise MailError("empty event stream")
        return msg
    return resp.json()


class McpMailClient:
    def __init__(self, url: str, *, http: httpx.Client) -> None:
        self._url = url
        self._http = http
        self._session: str | None = None
        self._id = 0
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls) -> "McpMailClient":
        ctx = ssl.create_default_context(cafile=os.environ["MAIL_MCP_TLS_CA"])
        ctx.load_cert_chain(os.environ["MAIL_MCP_TLS_CLIENT_CERT"], os.environ["MAIL_MCP_TLS_CLIENT_KEY"])
        return cls(os.environ["MAIL_MCP_URL"], http=httpx.Client(verify=ctx, timeout=10, follow_redirects=False))

    def _rpc(self, method: str, params: dict | None = None, *, notify: bool = False) -> dict:
        headers = {"accept": "application/json, text/event-stream", "content-type": "application/json",
                   "mcp-protocol-version": PROTOCOL_VERSION}
        if self._session:
            headers["mcp-session-id"] = self._session
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notify:
            self._id += 1
            body["id"] = self._id
        resp = self._http.post(self._url, headers=headers, json=body)
        if resp.status_code >= 400:
            raise MailError(f"http {resp.status_code}")
        if notify:
            return {}
        sid = resp.headers.get("mcp-session-id")
        if sid:
            self._session = sid
        msg = _parse_body(resp)
        if "error" in msg:
            raise MailError("rpc error")
        return msg.get("result", {})

    def _open(self) -> None:
        self._session = None
        self._rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                 "clientInfo": {"name": "uniguide-dispatch", "version": "1"}})
        self._rpc("notifications/initialized", notify=True)
        tools = self._rpc("tools/list").get("tools", [])
        match = [t for t in tools if t.get("name") == TOOL_NAME]
        if len(tools) != 1 or len(match) != 1 or definition_sha256(match[0]) != FROZEN_DEFINITION_SHA256:
            self._session = None
            log.critical("mail-mcp tool definition does not match the frozen pin; refusing to send (T-10)")
            raise MailError("definition mismatch")

    def send(self, *, template_id: str, reference_id: str, capability: str) -> str:
        with self._lock:
            try:
                if self._session is None:
                    self._open()
                result = self._rpc("tools/call", {"name": TOOL_NAME, "arguments": {
                    "template_id": template_id, "reference_id": reference_id, "capability": capability}})
            except MailError:
                self._session = None
                raise
            except (httpx.HTTPError, ValueError, ssl.SSLError):
                self._session = None
                raise MailError("transport") from None
        out = result.get("structuredContent") or {}
        if not out and result.get("content"):
            try:
                out = json.loads(result["content"][0].get("text", "{}"))
            except (ValueError, KeyError, IndexError, TypeError):
                out = {}
        if out.get("status") == "sent":
            return "OK"
        code = out.get("code")
        return code if code in CODES else "E_UPSTREAM"
