"""Run Cohere Transcribe 2.0 in-process with Hugging Face Transformers.

Follows the usage on the model card (https://huggingface.co/CohereLabs/cohere-transcribe-2.0):

    processor = AutoProcessor.from_pretrained(model_id)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(model_id, ...)
    inputs = processor.apply_transcription_request(audio, language="en", transcript_mode="clean")
    outputs = model.generate(**inputs, max_new_tokens=...)
    text = processor.decode(outputs, skip_special_tokens=True, ...)

`language=None` asks the model to identify the language itself.

Inference is serialised per process with a lock (one model copy per GPU) and run
in a worker thread so the API stays responsive. Scale out with more GPU
processes, or use the vLLM engine, which batches concurrent requests.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from typing import Any

import numpy as np

from ...config import Settings
from .base import EngineError, Mode, TranscriptionEngine

log = logging.getLogger(__name__)


class TransformersEngine(TranscriptionEngine):
    name = "transformers"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.model_id = settings.stt_model_id
        self._model: Any = None
        self._processor: Any = None
        self._lock = asyncio.Lock()
        self._torch: Any = None

    async def load(self) -> None:
        await asyncio.to_thread(self._load_sync)

    def _load_sync(self) -> None:
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

        self._torch = torch
        token = self.settings.hf_token.get_secret_value() if self.settings.hf_token else None
        device = self.settings.stt_device
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cpu":
            log.warning("Cohere Transcribe is running on CPU; expect slow transcription.")
        dtype_name = self.settings.stt_dtype
        if dtype_name == "auto":
            dtype_name = "bfloat16" if device.startswith("cuda") else "float32"
        dtype = getattr(torch, dtype_name)

        log.info("Loading %s on %s (%s)", self.model_id, device, dtype_name)
        self._processor = AutoProcessor.from_pretrained(self.model_id, token=token)
        self._model = AutoModelForSpeechSeq2Seq.from_pretrained(
            self.model_id, token=token, torch_dtype=dtype
        ).to(device)
        self._model.eval()
        # Warm up so the first user request does not pay for CUDA kernel compilation.
        self._run_batch([np.zeros(16_000, dtype=np.float32)], "en", "clean")
        log.info("Model ready")

    def _run_batch(self, segments: list[np.ndarray], language: str | None, mode: Mode) -> list[str]:
        torch, processor, model = self._torch, self._processor, self._model
        kwargs: dict[str, Any] = {"language": language, "transcript_mode": mode}
        params = inspect.signature(processor.apply_transcription_request).parameters
        if "sampling_rate" in params:
            kwargs["sampling_rate"] = 16_000
        audio: Any = segments if len(segments) > 1 else segments[0]
        if len(segments) > 1:
            kwargs["language"] = [language] * len(segments)
        inputs = processor.apply_transcription_request(audio, **kwargs)
        inputs = inputs.to(model.device, dtype=model.dtype)
        with torch.inference_mode():
            outputs = model.generate(
                **inputs,
                max_new_tokens=self.settings.stt_max_new_tokens,
                do_sample=False,  # greedy/beam decoding only: deterministic, no sampling.
            )
        decode_kwargs: dict[str, Any] = {"skip_special_tokens": True}
        if "audio_chunk_index" in inputs:
            decode_kwargs["audio_chunk_index"] = inputs["audio_chunk_index"]
        decoded = processor.decode(outputs, **decode_kwargs)
        texts = [decoded] if isinstance(decoded, str) else list(decoded)
        if len(texts) != len(segments):
            raise EngineError(
                f"Model returned {len(texts)} transcripts for {len(segments)} segments", retryable=False
            )
        return [t.strip() for t in texts]

    async def transcribe(self, segments: list[np.ndarray], language: str | None, mode: Mode) -> list[str]:
        if self._model is None:
            raise EngineError("Model is still loading")
        results: list[str] = []
        bs = max(1, self.settings.stt_batch_size)
        for i in range(0, len(segments), bs):
            batch = segments[i : i + bs]
            async with self._lock:
                try:
                    results += await asyncio.to_thread(self._run_batch, batch, language, mode)
                except EngineError:
                    raise
                except self._torch.cuda.OutOfMemoryError as exc:  # type: ignore[union-attr]
                    self._torch.cuda.empty_cache()
                    raise EngineError("GPU out of memory") from exc
                except Exception as exc:  # pragma: no cover - depends on the GPU runtime
                    log.exception("Inference failed")
                    raise EngineError(f"Inference failed: {exc}") from exc
        return results

    async def health(self) -> dict:
        info = {"engine": self.name, "model": self.model_id, "ready": self._model is not None}
        torch = self._torch
        if torch is not None and torch.cuda.is_available():
            info["gpu_memory_allocated_mb"] = round(torch.cuda.memory_allocated() / 2**20)
        return info
