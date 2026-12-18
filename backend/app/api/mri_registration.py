"""Loopback WebView display registration; persist only the transform and quality metrics."""
import hashlib
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.api_contract import error_response
from app.core.config import STORAGE_DIR
from app.scientific.primitives.automatic_mri import fit_display
from app.scientific.primitives.mri_registration import TEMPLATE_SHA256

router = APIRouter()
_lock = Lock()


class Grid(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    shape: tuple[int, int, int]
    affine: list[list[float]] = Field(max_length=4)
    data: str = Field(max_length=1900000)


class Registration(BaseModel):
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    template_sha256: str
    template: Grid
    native: Grid


class MappingResult(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    digest: str
    version: str
    affine: list[list[float]]
    score: float = Field(ge=.48, le=1.000001)
    coverage: float = Field(ge=.985, le=1)


@router.post("/api/source-localization/register-mri", response_model=MappingResult)
def register_mri(payload: Registration, request: Request):
    version = "t1-ras-ncc-v1"
    if payload.template_sha256 != TEMPLATE_SHA256:
        return error_response(request, 409, "MRI_TEMPLATE_CHANGED", "标准影像版本不匹配")
    key = hashlib.sha256((version + payload.model_dump_json()).encode()).hexdigest()
    path = STORAGE_DIR / "individual-source" / "registration" / (key + ".json")
    with _lock:
        try:
            cached = MappingResult.model_validate_json(path.read_bytes())
            if cached.digest == payload.digest and cached.version == version:
                return cached
        except (OSError, ValidationError):
            pass
        try:
            affine, score, coverage = fit_display(payload.template, payload.native)
            result = MappingResult(digest=payload.digest, version=version, affine=affine, score=score, coverage=coverage)
        except ValueError as exc:
            return error_response(request, 409, "MRI_REGISTRATION_REJECTED", str(exc))
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix("." + uuid4().hex)
            temp.write_text(result.model_dump_json(), encoding="utf-8")
            temp.replace(path)
        except OSError:
            pass
        return result
