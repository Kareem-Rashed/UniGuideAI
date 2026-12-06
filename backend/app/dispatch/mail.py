"""Tool dispatch -> mail-mcp client (flow 15; C-13 for T-10, T-15). Owner: Kirollos.

`MailClient.send()` returns "OK" or a fixed error code. The concrete MCP transport is wired in
`default_mail_client()`; until mail-mcp is configured (MAIL_MCP_URL unset) every send fails with
E_UPSTREAM, i.e. closed.
"""

from __future__ import annotations

import os
from typing import Protocol


class MailError(Exception):
    pass


class MailClient(Protocol):
    def send(self, *, template_id: str, reference_id: str, capability: str) -> str: ...


class _Unconfigured:
    def send(self, *, template_id: str, reference_id: str, capability: str) -> str:
        raise MailError("mail-mcp not configured")


def default_mail_client() -> MailClient:
    if not os.environ.get("MAIL_MCP_URL"):
        return _Unconfigured()
    from .mcp_client import McpMailClient     # added with the mail-mcp transport
    return McpMailClient.from_env()
