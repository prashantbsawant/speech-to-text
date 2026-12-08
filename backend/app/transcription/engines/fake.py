"""Test double. Refused unless APP_ENV=test; it never serves real users."""

from __future__ import annotations

import asyncio

import numpy as np

from .base import EngineError, Mode, TranscriptionEngine


class FakeEngine(TranscriptionEngine):
    name = "fake"
    model_id = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[int, str | None, Mode]] = []
        self.fail_next: int = 0
        self.delay_s: float = 0.0

    async def transcribe(self, segments: list[np.ndarray], language: str | None, mode: Mode) -> list[str]:
        self.calls.append((len(segments), language, mode))
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if self.fail_next:
            self.fail_next -= 1
            raise EngineError("simulated inference failure")
        return [f"segment {round(seg.size / 16000)}s {mode}" for seg in segments]
