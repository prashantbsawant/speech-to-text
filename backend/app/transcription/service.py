"""Transcription jobs: temporary audio storage, the async worker pool and the pipeline.

Pipeline per job:
  upload (validated, streamed to a private temp file)
  -> decode to 16 kHz mono (ffmpeg, duration-capped)
  -> reject recordings with no speech
  -> condition levels
  -> split at pauses into <=30 s chunks, skip silent chunks
  -> Cohere Transcribe 2.0 (via the configured engine)
  -> join chunk transcripts in order, quality checks
  -> result returned on GET /status; the audio file is deleted.

Audio is never kept permanently. It is deleted as soon as a job succeeds, when
the user deletes the job, or when the job expires (STT_JOB_TTL_S). A failed
job keeps its audio until expiry only so that "Retry" does not need a re-upload.

Job state lives in this process. Run one API process per job store; to scale
horizontally, put the store in Redis (the JobStore interface is small) and
scale the GPU inference servers behind the openai_compatible engine.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np

from ..config import Settings
from . import audio as audio_mod
from . import metrics
from .chunking import plan_chunks
from .engines import EngineError, Mode, TranscriptionEngine
from .languages import detect_language_from_text, text_direction
from .postprocess import join_segments, quality_warnings

log = logging.getLogger(__name__)

Status = Literal["created", "queued", "processing", "completed", "failed", "cancelled"]
TERMINAL = {"completed", "failed", "cancelled"}


@dataclass
class JobError:
    code: str
    message: str
    retryable: bool


@dataclass
class Job:
    id: str
    owner: str
    language: str | None
    mode: Mode
    context: str | None
    client_request_id: str | None
    status: Status = "created"
    stage: str = "Waiting for audio"
    progress: float = 0.0
    chunks_total: int = 0
    chunks_done: int = 0
    duration_s: float | None = None
    speech_s: float | None = None
    transcript: str | None = None
    detected_language: str | None = None
    direction: str = "ltr"
    warnings: list[str] = field(default_factory=list)
    error: JobError | None = None
    audio_path: Path | None = None
    audio_sha256: str | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    uploaded_at: float | None = None
    attempts: int = 0
    cancel_requested: bool = False

    def public(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "stage": self.stage,
            "progress": round(self.progress, 3),
            "chunks_total": self.chunks_total,
            "chunks_done": self.chunks_done,
            "language": self.language or "auto",
            "mode": self.mode,
            "duration_s": self.duration_s,
            "transcript": self.transcript,
            "detected_language": self.detected_language,
            "direction": self.direction,
            "warnings": self.warnings,
            "error": None
            if self.error is None
            else {"code": self.error.code, "message": self.error.message, "retryable": self.error.retryable},
            "can_retry": self.status == "failed" and bool(self.error and self.error.retryable),
            "audio_retained": self.audio_path is not None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class ServiceError(Exception):
    def __init__(self, status_code: int, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable


class TranscriptionService:
    def __init__(self, settings: Settings, engine: TranscriptionEngine) -> None:
        self.settings = settings
        self.engine = engine
        self.jobs: dict[str, Job] = {}
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self._workers: list[asyncio.Task] = []
        self._sweeper: asyncio.Task | None = None
        base = settings.stt_temp_dir
        if base:
            base.mkdir(parents=True, exist_ok=True)
        self.temp_dir = Path(tempfile.mkdtemp(prefix="stt-", dir=base))
        os.chmod(self.temp_dir, 0o700)

    # --- lifecycle ---------------------------------------------------------------
    async def start(self) -> None:
        for i in range(max(1, self.settings.stt_worker_concurrency)):
            self._workers.append(asyncio.create_task(self._worker(), name=f"stt-worker-{i}"))
        self._sweeper = asyncio.create_task(self._sweep_forever(), name="stt-sweeper")

    async def stop(self) -> None:
        for task in [*self._workers, *([self._sweeper] if self._sweeper else [])]:
            task.cancel()
        for task in self._workers:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # --- API operations -------------------------------------------------------------
    def create(self, owner: str, language: str | None, mode: Mode, context: str | None,
               client_request_id: str | None) -> Job:  # fmt: skip
        if client_request_id:
            for job in self.jobs.values():
                if job.owner == owner and job.client_request_id == client_request_id:
                    return job  # the same request sent twice (e.g. a network retry)
        active = sum(1 for j in self.jobs.values() if j.status not in TERMINAL)
        if active >= self.settings.stt_max_queued_jobs:
            raise ServiceError(503, "busy", "The transcription service is busy. Please try again shortly.", True)
        job = Job(
            id=uuid.uuid4().hex,
            owner=owner,
            language=language,
            mode=mode,
            context=context,
            client_request_id=client_request_id,
        )
        self.jobs[job.id] = job
        return job

    def get(self, job_id: str, owner: str) -> Job:
        job = self.jobs.get(job_id)
        if job is None or job.owner != owner:
            raise ServiceError(404, "not_found", "Transcription not found or expired.")
        return job

    async def attach_audio(self, job: Job, stream, content_type: str | None) -> Job:
        """Store the uploaded audio and queue the job. Idempotent for a job already in flight."""
        if job.status in ("queued", "processing", "completed"):
            return job  # duplicate submit: don't transcribe twice
        if job.status == "cancelled":
            raise ServiceError(409, "cancelled", "This transcription was cancelled.")

        limit = int(self.settings.stt_max_upload_mb * 1024 * 1024)
        path = self.temp_dir / f"{job.id}.upload"
        digest = hashlib.sha256()
        size = 0
        head = b""
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                while chunk := await stream.read(256 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise ServiceError(
                            413, "too_large", f"The recording exceeds the {self.settings.stt_max_upload_mb:g} MB limit."
                        )
                    if len(head) < 64:
                        head += chunk[: 64 - len(head)]
                    digest.update(chunk)
                    out.write(chunk)
            if size == 0:
                raise ServiceError(400, "empty_audio", "The recording is empty.")
            audio_mod.validate_upload(head, content_type)
        except audio_mod.AudioError as exc:
            path.unlink(missing_ok=True)
            metrics.FAILURES.labels(exc.code).inc()
            raise ServiceError(415, exc.code, exc.message) from exc
        except BaseException:
            path.unlink(missing_ok=True)
            raise

        self._drop_audio(job)
        job.audio_path = path
        job.audio_sha256 = digest.hexdigest()
        self._enqueue(job)
        return job

    def retry(self, job: Job) -> Job:
        if job.status in ("queued", "processing", "completed"):
            return job
        if job.status != "failed" or job.audio_path is None or not job.audio_path.exists():
            raise ServiceError(409, "not_retryable", "Please record or upload the audio again.")
        self._enqueue(job)
        return job

    def delete(self, job: Job) -> None:
        job.cancel_requested = True
        if job.status not in TERMINAL:
            job.status = "cancelled"
            metrics.JOBS.labels("cancelled", job.mode, job.language or "auto").inc()
        self._drop_audio(job)
        job.transcript = None
        self.jobs.pop(job.id, None)

    # --- internals --------------------------------------------------------------------
    def _enqueue(self, job: Job) -> None:
        job.status = "queued"
        job.stage = "Waiting in queue"
        job.progress = 0.0
        job.chunks_done = 0
        job.error = None
        job.warnings = []
        job.uploaded_at = time.time()
        job.updated_at = time.time()
        self.queue.put_nowait(job.id)
        metrics.QUEUE_DEPTH.set(self.queue.qsize())

    def _drop_audio(self, job: Job) -> None:
        if job.audio_path is not None:
            job.audio_path.unlink(missing_ok=True)
            job.audio_path = None

    def _update(self, job: Job, stage: str, progress: float) -> None:
        job.stage = stage
        job.progress = max(job.progress, min(1.0, progress))
        job.updated_at = time.time()

    def _fail(self, job: Job, code: str, message: str, retryable: bool) -> None:
        job.status = "failed"
        job.stage = "Failed"
        job.error = JobError(code, message, retryable)
        job.updated_at = time.time()
        if not retryable:
            self._drop_audio(job)
        metrics.FAILURES.labels(code).inc()
        metrics.JOBS.labels("failed", job.mode, job.language or "auto").inc()

    async def _worker(self) -> None:
        while True:
            job_id = await self.queue.get()
            metrics.QUEUE_DEPTH.set(self.queue.qsize())
            job = self.jobs.get(job_id)
            if job is None or job.cancel_requested or job.status != "queued":
                continue
            metrics.ACTIVE.inc()
            try:
                await self._process(job)
            except Exception:  # never let one job kill the worker
                log.exception("Unexpected error in job %s", job_id)
                self._fail(job, "internal_error", "Something went wrong while transcribing. Please retry.", True)
            finally:
                metrics.ACTIVE.dec()

    async def _process(self, job: Job) -> None:
        started = time.monotonic()
        job.status = "processing"
        job.attempts += 1
        self._update(job, "Preparing audio", 0.02)
        assert job.audio_path is not None
        try:
            pcm = await audio_mod.decode_to_pcm(job.audio_path, self.settings.stt_max_duration_s)
        except audio_mod.AudioError as exc:
            self._fail(job, exc.code, exc.message, retryable=False)
            return
        if job.cancel_requested:
            return

        job.duration_s = round(pcm.size / audio_mod.SAMPLE_RATE, 2)
        if job.duration_s < self.settings.stt_min_duration_s:
            self._fail(job, "too_short", "The recording is too short. Hold the mic a little longer.", False)
            return
        stats = audio_mod.analyse_speech(pcm)
        job.speech_s = stats.speech_seconds
        if stats.speech_seconds < 0.25:
            self._fail(job, "no_speech", "No speech was detected. Check your microphone and try again.", False)
            return
        if stats.snr_db < 6:
            job.warnings.append("low_audio_quality")

        pcm = audio_mod.condition(pcm)
        chunks = plan_chunks(pcm, self.settings.stt_chunk_target_s, self.settings.stt_chunk_max_s)
        # Silent chunks are not sent to the model: asking an ASR model to transcribe
        # silence is the main way it invents words.
        voiced = [c for c in chunks if audio_mod.has_speech(pcm[c.start : c.end], 0.15)]
        job.chunks_total = len(voiced)
        self._update(job, "Converting speech to text", 0.1)

        batch = max(1, self.settings.stt_batch_size)
        texts: list[str] = []
        for i in range(0, len(voiced), batch):
            if job.cancel_requested:
                return
            group = voiced[i : i + batch]
            t0 = time.monotonic()
            try:
                texts += await self.engine.transcribe(
                    [pcm[c.start : c.end] for c in group], job.language, job.mode
                )
            except EngineError as exc:
                log.warning("Engine error for job %s: %s", job.id, exc)
                self._fail(
                    job,
                    "engine_error",
                    "The speech recognition service is unavailable right now. Please retry."
                    if exc.retryable
                    else "The speech recognition service could not process this recording.",
                    exc.retryable,
                )
                return
            metrics.INFERENCE_LATENCY.observe(time.monotonic() - t0)
            job.chunks_done += len(group)
            self._update(job, "Converting speech to text", 0.1 + 0.85 * job.chunks_done / max(1, len(voiced)))

        if job.cancel_requested:
            return
        transcript = join_segments(texts, job.language)
        job.transcript = transcript
        job.detected_language = job.language or detect_language_from_text(transcript)
        job.direction = text_direction(transcript)
        job.warnings += quality_warnings(transcript, stats.speech_seconds)
        if not transcript:
            job.warnings.append("no_words_recognised")
        job.status = "completed"
        self._update(job, "Done", 1.0)
        self._drop_audio(job)  # privacy: the audio is not needed any more

        elapsed = time.monotonic() - started
        metrics.JOBS.labels("completed", job.mode, job.language or "auto").inc()
        metrics.JOB_LATENCY.observe(time.time() - (job.uploaded_at or job.created_at))
        metrics.AUDIO_SECONDS.inc(job.duration_s)
        metrics.REAL_TIME_FACTOR.observe(elapsed / max(job.duration_s, 0.1))
        log.info(
            "job=%s duration=%.1fs chunks=%d elapsed=%.2fs mode=%s lang=%s",
            job.id, job.duration_s, len(voiced), elapsed, job.mode, job.language or "auto",
        )  # fmt: skip

    async def _sweep_forever(self) -> None:
        while True:
            await asyncio.sleep(60)
            self.sweep()

    def sweep(self, now: float | None = None) -> int:
        """Purge expired jobs and their audio. Returns the number of jobs removed."""
        now = now or time.time()
        ttl = self.settings.stt_job_ttl_s
        expired = [j for j in self.jobs.values() if now - j.updated_at > ttl]
        for job in expired:
            job.cancel_requested = True
            self._drop_audio(job)
            self.jobs.pop(job.id, None)
        # Orphaned files (e.g. from a crash between write and bookkeeping).
        known = {j.audio_path for j in self.jobs.values() if j.audio_path}
        for path in self.temp_dir.glob("*.upload"):
            if path not in known and now - path.stat().st_mtime > ttl:
                path.unlink(missing_ok=True)
        return len(expired)


