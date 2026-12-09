"""Tool schemas (contract 2, owner: Kirollos). Frozen at end of Phase 0.

Seven tools, exactly as in M1 §2.2. Rules enforced by these types:
- No tool takes student_id, a recipient address or raw SQL (invariant 3, §13).
- No approval tool exists (invariant 2). `TOOLS` is the complete list; anything else is E_UNKNOWN_TOOL.
- Section IDs match ^[A-Z]{4}-[0-9]{4}-[0-9]{2}$; template IDs are an enum; free text is length-capped.
- Results are typed fields plus an optional `untrusted_text`, which is the only place free text
  (petition justification, advisor notes) may appear, and which taints the turn (C-10, C-11).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .errors import OK, ErrorCode

SECTION_ID_RE = r"^[A-Z]{4}-[0-9]{4}-[0-9]{2}$"
COURSE_CODE_RE = r"^[A-Z]{4}-[0-9]{4}$"
REFERENCE_RE = r"^([A-Z]{4}-[0-9]{4}-[0-9]{2}|P[0-9]{1,10})$"   # a section ID or "P<petition_id>"
MAX_FREE_TEXT = 1000

SectionId = Annotated[str, StringConstraints(pattern=SECTION_ID_RE)]
CourseCode = Annotated[str, StringConstraints(pattern=COURSE_CODE_RE)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


# ------------------------------------------------------------------ arguments

class GetMyRecordArgs(_Strict):
    pass


class CheckSectionArgs(_Strict):
    section_id: SectionId


class RegisterSectionArgs(_Strict):
    section_id: SectionId


class DropSectionArgs(_Strict):
    section_id: SectionId


# Kinds the agent may FILE with submit_petition. transfer_credit is deliberately absent: only the database's
# transfer rule (migrations 008/010) files those, from a parsed syllabus. Comments, not docstrings: pydantic would
# copy a docstring into the tool schema the model sees (no internals in prompts, T-13).
class PetitionKind(StrEnum):
    prereq_waiver = "prereq_waiver"
    overload = "overload"
    closed_section = "closed_section"


# Kinds get_petition_status may REPORT: everything in D6, including database-filed transfer petitions.
class PetitionListedKind(StrEnum):
    prereq_waiver = "prereq_waiver"
    overload = "overload"
    closed_section = "closed_section"
    transfer_credit = "transfer_credit"


class SubmitPetitionArgs(_Strict):
    course_code: CourseCode
    kind: PetitionKind
    justification: Annotated[str, StringConstraints(min_length=1, max_length=MAX_FREE_TEXT)]


class GetPetitionStatusArgs(_Strict):
    pass


class TemplateId(StrEnum):
    enrollment_confirmed = "enrollment_confirmed"
    drop_confirmed = "drop_confirmed"
    petition_submitted = "petition_submitted"
    petition_decided = "petition_decided"


class SendNotificationArgs(_Strict):
    template_id: TemplateId
    reference_id: Annotated[str, StringConstraints(pattern=REFERENCE_RE)]


# ------------------------------------------------------------------ registry

@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: type[_Strict]
    side_effect: bool
    denied_when_tainted: bool = False   # invariant 5
    taints_turn: bool = False           # result can carry untrusted free text
    needs_confirm: bool = False         # drop: student Confirm bound to the exact call (C-07)


TOOLS: dict[str, ToolSpec] = {t.name: t for t in (
    ToolSpec("get_my_record", "Return the caller's own transcript, holds, current sections and credits.",
             GetMyRecordArgs, side_effect=False),
    ToolSpec("check_section", "Return seats, schedule and prerequisites of one section.",
             CheckSectionArgs, side_effect=False),
    ToolSpec("register_section", "Enroll the caller in a section if every enrollment rule passes.",
             RegisterSectionArgs, side_effect=True, denied_when_tainted=True),
    ToolSpec("drop_section", "Drop one of the caller's sections. Calling it shows the student a Confirm button for this exact drop; "
             "nothing is dropped until they press it.",
             DropSectionArgs, side_effect=True, denied_when_tainted=True, needs_confirm=True),
    ToolSpec("submit_petition", "File a prerequisite-waiver, overload or closed-section petition for an advisor to decide.",
             SubmitPetitionArgs, side_effect=True),
    ToolSpec("get_petition_status", "List the caller's petitions and their status.",
             GetPetitionStatusArgs, side_effect=False, taints_turn=True),
    ToolSpec("send_notification", "Email the caller a fixed template about their own enrollment or petition.",
             SendNotificationArgs, side_effect=True),
)}

assert len(TOOLS) == 7
assert not any("approve" in n or "override" in n for n in TOOLS), "invariant 2: no approval tool"


def parse_args(tool: str, raw: str | dict[str, Any]) -> _Strict:
    """Validate model-proposed arguments (the JSON string from the model, or a dict).
    Raises KeyError for unknown tools, ValidationError for bad args. Validation always runs in
    strict JSON mode, so the rules are the same whichever form the caller holds."""
    spec = TOOLS[tool]
    text = raw if isinstance(raw, str) else json.dumps(raw)
    return spec.args.model_validate_json(text)


def openai_tool_schemas() -> list[dict[str, Any]]:
    """Strict function schemas for the OpenAI tools parameter (4.2)."""
    out = []
    for spec in TOOLS.values():
        schema = spec.args.model_json_schema()
        schema.pop("title", None)
        schema["additionalProperties"] = False
        schema.setdefault("properties", {})
        schema["required"] = list(schema["properties"])
        for prop in schema["properties"].values():
            prop.pop("title", None)
        for d in schema.get("$defs", {}).values():
            d.pop("title", None)
        out.append({"type": "function",
                    "function": {"name": spec.name, "description": spec.description,
                                 "strict": True, "parameters": schema}})
    return out


# ------------------------------------------------------------------ results

class CompletedCourse(_Strict):
    course_code: CourseCode
    grade: Literal["A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "F", "W"]


class ApprovedWaiver(_Strict):
    course_code: CourseCode
    kind: PetitionKind


class MyRecord(_Strict):
    completed: list[CompletedCourse]
    holds: list[Literal["financial", "registrar", "advising"]]
    enrolled: list[SectionId]
    credits: int
    # NVTU courses credited by transfer (migration 008). They satisfy prerequisites in app_register exactly
    # like a passed course, so the agent must see them. Course codes only, from the table SQL writes: the
    # external course code (Q-LLM output) is deliberately left out, so this carries no free text (C-11).
    transfer_credits: list[CourseCode] = []
    # Approved petitions, as typed fields only (course code + kind; never the justification or the advisor's note).
    # app_register honours them (a prereq_waiver skips the prerequisite check, etc.), so the agent must see them
    # without calling get_petition_status, whose free-text result taints the turn and so blocks registration.
    approved_waivers: list[ApprovedWaiver] = []


class SectionInfo(_Strict):
    section_id: SectionId
    course_code: CourseCode
    schedule: Annotated[str, StringConstraints(max_length=100)]
    capacity: int
    seats_taken: int
    prerequisites: list[CourseCode]


class SectionChanged(_Strict):
    section_id: SectionId
    notified: bool = False        # the confirmation email went out automatically (Tool dispatch, not the model)


class PetitionCreated(_Strict):
    petition_id: int
    notified: bool = False        # the confirmation email went out automatically (Tool dispatch, not the model)


class PetitionItem(_Strict):
    petition_id: int
    course_code: CourseCode
    kind: PetitionListedKind
    status: Literal["open", "approved", "rejected"]


class PetitionList(_Strict):
    items: list[PetitionItem]


class NotificationSent(_Strict):
    template_id: TemplateId


ResultData = MyRecord | SectionInfo | SectionChanged | PetitionCreated | PetitionList | NotificationSent


class ToolResult(_Strict):
    """What Tool dispatch returns to the harness (flow 11b)."""
    tool: str
    code: str = Field(description="'OK' or an ErrorCode value")
    data: ResultData | None = None
    untrusted_text: Annotated[str, StringConstraints(max_length=MAX_FREE_TEXT * 3)] | None = None

    @property
    def ok(self) -> bool:
        return self.code == OK

    @classmethod
    def error(cls, tool: str, code: ErrorCode) -> "ToolResult":
        return cls(tool=tool, code=code.value)
