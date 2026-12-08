"""The interface every speech-recognition backend implements.

The rest of the service only talks to `TranscriptionEngine`, so the model or
the way it is served can be swapped (a newer Cohere Transcribe release, a
different serving stack) by adding an engine and changing STT_ENGINE.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal

import numpy as np

Mode = Literal["clean", "verbatim"]


class EngineError(Exception):
    """Inference failed. `retryable` says whether trying again may help."""

    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


class TranscriptionEngine(ABC):
    name: str = "base"
    model_id: str = ""

    async def load(self) -> None:  # noqa: B027 - optional hook
        """Prepare the engine (load weights, open connections). Called once at startup."""

    async def close(self) -> None:  # noqa: B027 - optional hook
        """Release resources."""

    @abstractmethod
    async def transcribe(self, segments: list[np.ndarray], language: str | None, mode: Mode) -> list[str]:
        """Transcribe 16 kHz mono float32 segments (each <= ~30 s), returning one text per segment.

        `language` is an ISO 639-1 code, or None to let the model detect it.
        """

    async def health(self) -> dict:
        return {"engine": self.name, "model": self.model_id, "ready": True}
