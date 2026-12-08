"""Audio validation, decoding and preprocessing.

Everything the browser uploads is treated as untrusted. We check the container
signature, decode with ffmpeg into 16 kHz mono float32 (the model's input format)
under a hard duration cap, and apply light, accuracy-safe conditioning:

* DC offset removal and an 60 Hz high-pass (rumble, desk knocks, mains hum).
* Gain normalisation so quiet microphones reach a healthy level (capped, no clipping).

We deliberately do NOT apply aggressive noise suppression: spectral denoisers
remove speech detail and usually make ASR worse. Cohere Transcribe is trained on
noisy speech; the browser already applies its own noise suppression and echo
cancellation at capture time.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16_000
FRAME_S = 0.03

# Leading bytes of the containers we accept.
_SIGNATURES: list[tuple[int, bytes, str]] = [
    (0, b"\x1a\x45\xdf\xa3", "webm"),  # WebM / Matroska (Chrome, Firefox, Edge MediaRecorder)
    (0, b"OggS", "ogg"),
    (0, b"RIFF", "wav"),  # checked further for WAVE below
    (4, b"ftyp", "mp4"),  # MP4 / M4A (Safari MediaRecorder)
    (0, b"fLaC", "flac"),
    (0, b"ID3", "mp3"),
]

ALLOWED_MIME_PREFIXES = (
    "audio/webm",
    "audio/ogg",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/mp4",
    "audio/x-m4a",
    "audio/m4a",
    "audio/aac",
    "audio/mpeg",
    "audio/mp3",
    "audio/flac",
    "audio/x-flac",
    "video/webm",  # some browsers label audio-only WebM this way
    "video/mp4",
    "application/octet-stream",
)


class AudioError(Exception):
    """A problem with the user's audio. `code` is stable; `message` is shown to users."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def sniff_container(head: bytes) -> str | None:
    for offset, magic, name in _SIGNATURES:
        if head[offset : offset + len(magic)] == magic:
            if name == "wav" and head[8:12] != b"WAVE":
                continue
            return name
    # MPEG audio frame sync (MP3 without ID3, or ADTS AAC).
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        return "mpeg"
    return None


def validate_upload(head: bytes, content_type: str | None) -> str:
    """Return the container name, or raise AudioError for unsupported uploads."""
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype and not ctype.startswith(ALLOWED_MIME_PREFIXES):
        raise AudioError("unsupported_format", f"Unsupported audio type '{ctype}'.")
    container = sniff_container(head)
    if container is None:
        raise AudioError(
            "unsupported_format",
            "The file is not a supported audio format (WebM, Ogg, WAV, MP4/M4A, MP3 or FLAC).",
        )
    return container


async def _run(cmd: list[str], timeout: float) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise AudioError("decode_timeout", "The audio took too long to decode.") from None
    return proc.returncode or 0, out, err


async def probe_has_audio(path: Path) -> bool:
    code, out, _ = await _run(
        ["ffprobe", "-v", "error", "-show_streams", "-select_streams", "a", "-of", "json", str(path)],
        timeout=30,
    )
    if code != 0:
        return False
    try:
        return bool(json.loads(out or b"{}").get("streams"))
    except json.JSONDecodeError:
        return False


async def decode_to_pcm(path: Path, max_duration_s: float) -> np.ndarray:
    """Decode any supported file to 16 kHz mono float32 in [-1, 1].

    Decoding stops just past the duration limit, so an oversized file cannot make
    us allocate unbounded memory.
    """
    if not await probe_has_audio(path):
        raise AudioError("unsupported_format", "The file has no readable audio track.")
    cmd = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", str(path),
        "-t", f"{max_duration_s + 1:.3f}",
        "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE),
        "-af", "highpass=f=60",
        "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1",
    ]  # fmt: skip
    code, out, err = await _run(cmd, timeout=max(60.0, max_duration_s / 4))
    if code != 0:
        raise AudioError("decode_failed", "The audio file could not be decoded. It may be damaged.")
    pcm = np.frombuffer(out, dtype=np.float32).copy()
    if pcm.size == 0:
        raise AudioError("empty_audio", "The recording is empty.")
    if pcm.size / SAMPLE_RATE > max_duration_s:
        raise AudioError(
            "too_long",
            f"The recording is longer than the {int(max_duration_s // 60)} minute limit.",
        )
    return pcm


def frame_db(pcm: np.ndarray, frame_s: float = FRAME_S) -> np.ndarray:
    """Per-frame RMS level in dBFS."""
    n = max(1, int(SAMPLE_RATE * frame_s))
    usable = pcm[: (pcm.size // n) * n]
    if usable.size == 0:
        return np.array([20 * np.log10(np.sqrt(np.mean(pcm**2)) + 1e-10)])
    rms = np.sqrt(np.mean(usable.reshape(-1, n) ** 2, axis=1))
    return 20 * np.log10(rms + 1e-10)


@dataclass(frozen=True)
class SpeechStats:
    speech_seconds: float
    noise_floor_db: float
    speech_level_db: float
    snr_db: float


def speech_frames(db: np.ndarray) -> tuple[np.ndarray, float]:
    """Boolean mask of frames that are likely speech, and the estimated noise floor.

    An adaptive energy detector: frames well above the recording's own noise floor,
    and above an absolute floor of -55 dBFS. It is tuned to be permissive. Its job
    is only to recognise recordings (and chunks) that are clearly silent, so the
    model is never asked to transcribe nothing, which is when ASR models invent text.
    """
    floor = float(np.percentile(db, 10))
    threshold = max(floor + 9.0, -55.0)
    return db > threshold, floor


def analyse_speech(pcm: np.ndarray) -> SpeechStats:
    db = frame_db(pcm)
    mask, floor = speech_frames(db)
    # Ignore isolated blips (a click is not speech): need runs of >= 3 frames (90 ms).
    if mask.any():
        runs = np.convolve(mask.astype(int), np.ones(3, dtype=int), mode="same") >= 3
        mask = mask & np.convolve(runs.astype(int), np.ones(3, dtype=int), mode="same").astype(bool)
    if mask.sum() * FRAME_S < 0.25 and db.size >= 10 and float(np.median(db)) > -45 and float(np.std(db)) > 4:
        # No quiet stretch to calibrate against (the user spoke from the first to the
        # last frame), but the level is high and strongly modulated like speech,
        # not a constant hum: treat the clearly audible frames as speech.
        mask = db > -50
    speech_db = float(np.median(db[mask])) if mask.any() else floor
    return SpeechStats(
        speech_seconds=float(mask.sum() * FRAME_S),
        noise_floor_db=floor,
        speech_level_db=speech_db,
        snr_db=speech_db - floor,
    )


def has_speech(pcm: np.ndarray, min_speech_s: float = 0.25) -> bool:
    return analyse_speech(pcm).speech_seconds >= min_speech_s


def condition(pcm: np.ndarray) -> np.ndarray:
    """Remove DC offset and bring the level up to about -20 dBFS (gain capped at +24 dB)."""
    pcm = pcm - np.mean(pcm)
    stats = analyse_speech(pcm)
    if stats.speech_seconds > 0:
        gain_db = min(24.0, max(0.0, -20.0 - stats.speech_level_db))
        pcm = pcm * (10 ** (gain_db / 20))
    peak = float(np.max(np.abs(pcm))) if pcm.size else 0.0
    if peak > 0.99:
        pcm = pcm * (0.99 / peak)
    return pcm.astype(np.float32)
