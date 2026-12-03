"""Fixed plain-text email templates (invariant 8, C-13). Owner: Kirollos.

No model text ever reaches an email. Placeholders are filled only from D4/D6 values looked up by
the MCP server for the capability's `sub`; the recipient is the address on file in D4.
"""

TEMPLATES: dict[str, tuple[str, str]] = {
    "enrollment_confirmed": (
        "NVTU registration: enrolled in {section_id}",
        "You are now enrolled in section {section_id}.\n\nIf you did not request this, contact the registrar.\n",
    ),
    "drop_confirmed": (
        "NVTU registration: dropped {section_id}",
        "You have dropped section {section_id}.\n\nIf you did not request this, contact the registrar.\n",
    ),
    "petition_submitted": (
        "NVTU advising: petition {petition_ref} received",
        "Your petition {petition_ref} was submitted and is waiting for an advisor.\n",
    ),
    "petition_decided": (
        "NVTU advising: petition {petition_ref} decided",
        "Your petition {petition_ref} has been decided. Log in to the portal to see the outcome.\n",
    ),
}
