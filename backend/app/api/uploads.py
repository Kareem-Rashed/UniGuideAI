"""Student syllabus uploads (R4; C-16 for T-22). Owner: Kareem. Called only by the Next.js BFF.

POST /v1/uploads  {filename, content_b64, target_course?}  -> 201 UploadView (status parsed | failed)
                  target_course: the NVTU course the syllabus should count for. After parsing, the database
                  rule app_evaluate_transfer() grants transfer credit at >= 70% topic coverage and focus (010) or files a
                  transfer_credit petition (view.transfer).
                                           -> 400 {code} if the file is refused before parsing
                  Without target_course the view lists `suggestions`: the closest NVTU courses (read only).
POST /v1/uploads/{upload_id}/transfer  {course_code}  -> TransferOutcome  (the student confirmed a course)
GET  /v1/uploads                           -> {items: [UploadView]}  (the caller's own only)
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..contracts.errors import ErrorCode
from ..ingest import service
from ..ingest.checks import MAX_B64_CHARS
from .auth import Principal, require_student
from .errors import ApiError

router = APIRouter()


class UploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    filename: Annotated[str, Field(min_length=1, max_length=200)]
    content_b64: Annotated[str, Field(min_length=1, max_length=MAX_B64_CHARS + 4)]
    target_course: Annotated[str, StringConstraints(pattern=r"^[A-Z]{4}-[0-9]{4}$")] | None = None


@router.post("/v1/uploads", status_code=201)
def post_upload(body: UploadIn, who: Principal = Depends(require_student)) -> dict[str, Any]:
    try:
        view = service.handle_upload(who.subject, body.filename, body.content_b64, target_course=body.target_course)
    except service.UploadRejected as exc:
        raise ApiError(400, exc.code) from None
    return view.to_json()


class TransferIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    course_code: Annotated[str, StringConstraints(pattern=r"^[A-Z]{4}-[0-9]{4}$")]


UPLOAD_ID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"


@router.post("/v1/uploads/{upload_id}/transfer")
def post_transfer(body: TransferIn, upload_id: Annotated[str, Path(pattern=UPLOAD_ID)],
                  who: Principal = Depends(require_student)) -> dict[str, Any]:
    try:
        return service.request_transfer(who.subject, upload_id, body.course_code)
    except service.TransferNotFound:
        raise ApiError(404, ErrorCode.E_NOT_FOUND) from None


@router.get("/v1/uploads")
def get_uploads(who: Principal = Depends(require_student)) -> dict[str, Any]:
    return {"items": [v.to_json() for v in service.list_uploads(who.subject)]}
