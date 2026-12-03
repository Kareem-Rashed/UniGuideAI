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

Day 1 skeleton: FastMCP wiring lands on Day 3-4 (plan.md).
"""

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
