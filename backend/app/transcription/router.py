"""HTTP API for speech-to-text.

POST   /api/transcription/start        create a job (language, mode) -> {id, ...}
POST   /api/transcription/process      upload audio for a job (multipart), or retry a failed job
GET    /api/transcription/status/{id}  progress and, when done, the transcript
DELETE /api/transcription/{id}         cancel, and delete the audio and transcript
GET    /api/transcription/config       supported languages, modes and limits (for the UI)
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field, field_validator

from ..security import RateLimiter, client_id
from .languages import SUPPORTED_LANGUAGES, normalize_language
from .service import ServiceError, TranscriptionService

router = APIRouter(prefix="/api/transcription", tags=["transcription"])


def get_service(request: Request) -> TranscriptionService:
    return request.app.state.stt


def get_limiter(request: Request) -> RateLimiter:
    return request.app.state.stt_limiter


def _raise(exc: ServiceError):
    headers = {"Retry-After": "5"} if exc.status_code == 503 else None
    raise HTTPException(
        exc.status_code, {"code": exc.code, "message": exc.message, "retryable": exc.retryable}, headers=headers
    ) from exc


class StartRequest(BaseModel):
    language: str = "auto"
    mode: Literal["clean", "verbatim"] = "clean"
    context: str | None = Field(default=None, max_length=100)
    client_request_id: str | None = Field(default=None, max_length=100)

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str) -> str:
        normalize_language(v)  # raises ValueError -> 422
        return v


@router.get("/config")
async def config(request: Request):
    s = request.app.state.settings
    return {
        "languages": [{"code": "auto", "name": "Detect automatically", "native": "Auto", "dir": "auto"}]
        + [{"code": k, **v} for k, v in SUPPORTED_LANGUAGES.items()],
        "modes": [
            {"code": "clean", "name": "Clean", "description": "Removes filler words and repetitions."},
            {"code": "verbatim", "name": "Verbatim", "description": "Keeps every word as spoken."},
        ],
        "max_upload_mb": s.stt_max_upload_mb,
        "max_duration_s": s.stt_max_duration_s,
        "min_duration_s": s.stt_min_duration_s,
        "model": request.app.state.stt.engine.model_id,
    }


@router.post("/start", status_code=201)
async def start(
    body: StartRequest,
    owner: str = Depends(client_id),
    svc: TranscriptionService = Depends(get_service),
    limiter: RateLimiter = Depends(get_limiter),
):
    limiter.check(owner)
    try:
        job = svc.create(owner, normalize_language(body.language), body.mode, body.context, body.client_request_id)
    except ServiceError as exc:
        _raise(exc)
    return job.public()


@router.post("/process", status_code=202)
async def process(
    request: Request,
    id: str = Form(..., max_length=64),
    audio: UploadFile | None = File(None),
    retry: bool = Form(False),
    owner: str = Depends(client_id),
    svc: TranscriptionService = Depends(get_service),
):
    try:
        job = svc.get(id, owner)
        if audio is not None:
            job = await svc.attach_audio(job, audio, audio.content_type)
        elif retry:
            job = svc.retry(job)
        else:
            raise ServiceError(400, "missing_audio", "No audio was uploaded.")
    except ServiceError as exc:
        _raise(exc)
    finally:
        if audio is not None:
            await audio.close()
    return job.public()


@router.get("/status/{job_id}")
async def status(job_id: str, owner: str = Depends(client_id), svc: TranscriptionService = Depends(get_service)):
    try:
        return svc.get(job_id, owner).public()
    except ServiceError as exc:
        _raise(exc)


@router.delete("/{job_id}", status_code=204)
async def delete(job_id: str, owner: str = Depends(client_id), svc: TranscriptionService = Depends(get_service)):
    try:
        svc.delete(svc.get(job_id, owner))
    except ServiceError as exc:
        if exc.status_code != 404:  # deleting twice is fine
            _raise(exc)
