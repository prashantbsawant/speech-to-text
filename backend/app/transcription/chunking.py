"""Split long recordings into model-sized chunks at pauses.

Cohere Transcribe 2.0 attends to ~35 s of audio at a time. Longer recordings are
cut into contiguous, NON-overlapping chunks of at most `max_s` seconds. Each cut
is placed at the quietest stretch (a pause between words or sentences) in the
last part of the window. Because chunks do not overlap, no audio is
transcribed twice (no duplicated words), and because every sample belongs to
exactly one chunk, none is dropped (no missing words). Cutting inside pauses
means words are not split across chunks.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .audio import FRAME_S, SAMPLE_RATE, frame_db


@dataclass(frozen=True)
class Chunk:
    index: int
    start: int  # sample offsets into the full recording, end exclusive
    end: int

    @property
    def start_s(self) -> float:
        return self.start / SAMPLE_RATE

    @property
    def duration_s(self) -> float:
        return (self.end - self.start) / SAMPLE_RATE


def plan_chunks(pcm: np.ndarray, target_s: float = 25.0, max_s: float = 30.0) -> list[Chunk]:
    total = pcm.size
    max_len = int(max_s * SAMPLE_RATE)
    if total <= max_len:
        return [Chunk(0, 0, total)]

    frame = int(FRAME_S * SAMPLE_RATE)
    db = frame_db(pcm)
    # Smooth over ~300 ms so we find real pauses, not a single quiet frame mid-word.
    win = max(1, int(0.3 / FRAME_S))
    smooth = np.convolve(db, np.ones(win) / win, mode="same")

    min_len = int(max(5.0, target_s - 10.0) * SAMPLE_RATE)
    chunks: list[Chunk] = []
    start = 0
    while total - start > max_len:
        lo = (start + min_len) // frame
        hi = min((start + max_len) // frame, smooth.size)
        window = smooth[lo:hi]
        # Lowest energy wins; among near-equal candidates prefer the one closest to the target.
        target_f = (start + int(target_s * SAMPLE_RATE)) // frame
        best = float(window.min())
        candidates = np.flatnonzero(window <= best + 1.0) + lo
        cut_frame = int(candidates[np.argmin(np.abs(candidates - target_f))])
        cut = min(max(cut_frame * frame + frame // 2, start + 1), start + max_len)
        chunks.append(Chunk(len(chunks), start, cut))
        start = cut
    chunks.append(Chunk(len(chunks), start, total))
    return chunks
