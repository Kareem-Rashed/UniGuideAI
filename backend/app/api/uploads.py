"""Student syllabus uploads (R4; C-16 for T-22). Owner: Kareem. Called only by the Next.js BFF.

POST /v1/uploads  {filename, content_b64}  -> 201 UploadView (status parsed | failed)
                                           -> 400 {code} if the file is refused before parsing
GET  /v1/uploads                           -> {items: [UploadView]}  (the caller's own only)
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from ..ingest import service
from ..ingest.checks import MAX_B64_CHARS
from .auth import Principal, require_student
from .errors import ApiError

router = APIRouter()


class UploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    filename: Annotated[str, Field(min_length=1, max_length=200)]
    content_b64: Annotated[str, Field(min_length=1, max_length=MAX_B64_CHARS + 4)]


@router.post("/v1/uploads", status_code=201)
def post_upload(body: UploadIn, who: Principal = Depends(require_student)) -> dict[str, Any]:
    try:
        view = service.handle_upload(who.subject, body.filename, body.content_b64)
    except service.UploadRejected as exc:
        raise ApiError(400, exc.code) from None
    return view.to_json()


@router.get("/v1/uploads")
def get_uploads(who: Principal = Depends(require_student)) -> dict[str, Any]:
    return {"items": [v.to_json() for v in service.list_uploads(who.subject)]}
