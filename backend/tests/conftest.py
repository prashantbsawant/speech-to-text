import io
import subprocess
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.transcription.engines.fake import FakeEngine

SR = 16_000


def speech_like(seconds: float, seed: int = 0) -> np.ndarray:
    """Voiced, syllable-rate amplitude-modulated harmonics: loud enough to count as speech."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    f0 = 140 + 20 * np.sin(2 * np.pi * 0.5 * t)
    sig = sum(np.sin(2 * np.pi * k * np.cumsum(f0) / SR) / k for k in range(1, 6))
    envelope = 0.05 + 0.95 * np.sin(2 * np.pi * 2.5 * t) ** 2  # syllable-rate modulation
    return (0.2 * sig * envelope + 0.002 * rng.standard_normal(t.size)).astype(np.float32)


def silence(seconds: float, seed: int = 1, level: float = 0.001) -> np.ndarray:
    return (level * np.random.default_rng(seed).standard_normal(int(seconds * SR))).astype(np.float32)


def utterance(pattern: list[tuple[str, float]]) -> np.ndarray:
    return np.concatenate([speech_like(d, i) if kind == "s" else silence(d, i) for i, (kind, d) in enumerate(pattern)])


def wav_bytes(pcm: np.ndarray, sr: int = SR) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def webm_bytes(pcm: np.ndarray, tmp_path) -> bytes:
    src, dst = tmp_path / "in.wav", tmp_path / "out.webm"
    src.write_bytes(wav_bytes(pcm))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-c:a", "libopus", str(dst)], check=True)
    return dst.read_bytes()


@pytest.fixture
def engine():
    return FakeEngine()


@pytest.fixture
def settings(tmp_path):
    return Settings(
        app_env="test", stt_engine="fake", database_path=tmp_path / "test.db", stt_temp_dir=tmp_path / "audio",
        frontend_dist=tmp_path / "nodist", stt_max_upload_mb=5, stt_max_duration_s=300, stt_batch_size=2,
    )


@pytest.fixture
def client(settings, engine):
    app = create_app(settings, engine)
    with TestClient(app, headers={"X-Requested-With": "fetch"}) as c:
        yield c
