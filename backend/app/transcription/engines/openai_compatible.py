"""Call a GPU inference server that runs Cohere Transcribe 2.0.

Works with any server exposing the OpenAI-compatible
`POST /v1/audio/transcriptions` API for this model, in particular:

* vLLM with the official `CohereLabs/cohere-transcribe-2.0-vllm` weights
  (see deploy/vllm in this repository), self-hosted or in Kubernetes;
* a Hugging Face Inference Endpoint running that vLLM container.

The server batches concurrent requests on the GPU, so this engine sends a
recording's chunks in parallel (bounded) and reassembles them by index.
"""

from __future__ import annotations

import asyncio
import io
import logging
import random
import wave

import httpx
import numpy as np

from ...config import Settings
from .base import EngineError, Mode, TranscriptionEngine

log = logging.getLogger(__name__)


def to_wav_bytes(pcm: np.ndarray, sample_rate: int = 16_000) -> bytes:
    pcm16 = (np.clip(pcm, -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm16.tobytes())
    return buf.getvalue()


class OpenAICompatibleEngine(TranscriptionEngine):
    name = "openai_compatible"

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        self.model_id = settings.stt_remote_model
        headers = {}
        if settings.stt_remote_api_key:
            headers["Authorization"] = f"Bearer {settings.stt_remote_api_key.get_secret_value()}"
        self._client = httpx.AsyncClient(
            base_url=settings.stt_remote_url.rstrip("/"),
            headers=headers,
            timeout=httpx.Timeout(settings.stt_remote_timeout_s, connect=10.0),
            transport=transport,
        )
        self._parallel = asyncio.Semaphore(8)

    async def close(self) -> None:
        await self._client.aclose()

    async def _one(self, pcm: np.ndarray, language: str | None, mode: Mode) -> str:
        data = {
            "model": self.model_id,
            "response_format": "json",
            "temperature": "0",
            self.settings.stt_remote_mode_field: mode,
        }
        if language:
            data["language"] = language
        files = {"file": ("audio.wav", to_wav_bytes(pcm), "audio/wav")}
        attempts = self.settings.stt_remote_max_retries + 1
        for attempt in range(attempts):
            try:
                async with self._parallel:
                    resp = await self._client.post("/v1/audio/transcriptions", data=data, files=files)
            except httpx.TransportError as exc:
                err = EngineError(f"Inference server unreachable: {exc.__class__.__name__}")
            else:
                if resp.status_code == 200:
                    try:
                        return str(resp.json().get("text", "")).strip()
                    except ValueError as exc:
                        raise EngineError("Inference server returned invalid JSON", retryable=False) from exc
                retryable = resp.status_code in (408, 425, 429) or resp.status_code >= 500
                err = EngineError(f"Inference server error {resp.status_code}", retryable=retryable)
                if not retryable:
                    log.error("Inference server rejected request: %s %s", resp.status_code, resp.text[:500])
                    raise err
            if attempt + 1 < attempts:
                await asyncio.sleep(min(8.0, 0.5 * 2**attempt) + random.random() * 0.25)
        raise err

    async def transcribe(self, segments: list[np.ndarray], language: str | None, mode: Mode) -> list[str]:
        return list(await asyncio.gather(*(self._one(s, language, mode) for s in segments)))

    async def health(self) -> dict:
        info = {"engine": self.name, "model": self.model_id, "ready": False}
        try:
            resp = await self._client.get("/health", timeout=5.0)
            info["ready"] = resp.status_code == 200
        except httpx.HTTPError as exc:
            info["error"] = exc.__class__.__name__
        return info
