import asyncio

import numpy as np
import pytest

from app.transcription import audio
from app.transcription.chunking import plan_chunks
from app.transcription.languages import detect_language_from_text, normalize_language, text_direction
from app.transcription.postprocess import join_segments, quality_warnings, repetition_loop

from .conftest import SR, silence, speech_like, utterance, wav_bytes, webm_bytes


def test_sniff_and_validate():
    assert audio.sniff_container(wav_bytes(silence(0.1))[:64]) == "wav"
    assert audio.sniff_container(b"\x1a\x45\xdf\xa3" + b"\0" * 20) == "webm"
    assert audio.sniff_container(b"\0\0\0\x20ftypM4A " + b"\0" * 8) == "mp4"
    with pytest.raises(audio.AudioError) as e:
        audio.validate_upload(b"%PDF-1.7 ...", "audio/webm")
    assert e.value.code == "unsupported_format"
    with pytest.raises(audio.AudioError):
        audio.validate_upload(wav_bytes(silence(0.1))[:64], "text/html")


def test_decode_webm_resamples_to_16k_mono(tmp_path):
    pcm = speech_like(2.0)
    p = tmp_path / "a.webm"
    p.write_bytes(webm_bytes(pcm, tmp_path))
    out = asyncio.run(audio.decode_to_pcm(p, 60))
    assert out.dtype == np.float32
    assert abs(out.size / SR - 2.0) < 0.1


def test_decode_rejects_too_long_and_garbage(tmp_path):
    p = tmp_path / "long.wav"
    p.write_bytes(wav_bytes(speech_like(5.0)))
    with pytest.raises(audio.AudioError) as e:
        asyncio.run(audio.decode_to_pcm(p, 3))
    assert e.value.code == "too_long"
    g = tmp_path / "bad.webm"
    g.write_bytes(b"\x1a\x45\xdf\xa3" + b"garbage" * 100)
    with pytest.raises(audio.AudioError):
        asyncio.run(audio.decode_to_pcm(g, 60))


def test_speech_detection():
    assert not audio.has_speech(silence(3.0))
    assert not audio.has_speech(np.zeros(SR * 2, dtype=np.float32))
    assert audio.has_speech(utterance([("n", 1), ("s", 1), ("n", 1)]))
    # Quiet speech (about -40 dBFS) still counts.
    assert audio.has_speech(utterance([("n", 1), ("s", 1), ("n", 1)]) * 0.05)


def test_condition_boosts_quiet_audio_without_clipping():
    quiet = utterance([("n", 0.5), ("s", 2)]) * 0.05
    out = audio.condition(quiet)
    assert np.max(np.abs(out)) <= 0.99
    assert np.sqrt(np.mean(out**2)) > 3 * np.sqrt(np.mean(quiet**2))


def test_short_audio_is_one_chunk():
    pcm = speech_like(12)
    assert [(c.start, c.end) for c in plan_chunks(pcm)] == [(0, pcm.size)]


def test_chunks_cover_audio_exactly_and_cut_in_pauses():
    # ~2 minutes: 6-9 s phrases separated by 0.6 s pauses.
    rng = np.random.default_rng(3)
    pattern, pauses, pos = [], [], 0.0
    for i in range(16):
        d = float(rng.uniform(6, 9))
        pattern += [("s", d), ("n", 0.6)]
        pos += d
        pauses.append((pos, pos + 0.6))
        pos += 0.6
    pcm = utterance(pattern)
    chunks = plan_chunks(pcm, target_s=25, max_s=30)
    assert len(chunks) > 3
    # Contiguous, in order, no overlap, nothing missing.
    assert chunks[0].start == 0 and chunks[-1].end == pcm.size
    for a, b in zip(chunks, chunks[1:]):
        assert a.end == b.start
    assert sum(c.end - c.start for c in chunks) == pcm.size
    assert all(c.duration_s <= 30.0 for c in chunks)
    # Every cut falls inside a pause, so no word is split.
    for c in chunks[:-1]:
        t = c.end / SR
        assert any(lo - 0.05 <= t <= hi + 0.05 for lo, hi in pauses), t


def test_continuous_speech_still_respects_max_window():
    pcm = speech_like(95)
    chunks = plan_chunks(pcm, 25, 30)
    assert all(c.duration_s <= 30.0 for c in chunks)
    assert sum(c.end - c.start for c in chunks) == pcm.size


def test_join_segments():
    assert join_segments([" Hello  there.", "", "How are you? "]) == "Hello there. How are you?"
    assert join_segments(["今天天气很好。", "我们去公园吧。"], "zh") == "今天天气很好。我们去公园吧。"
    assert join_segments(["مرحبا بكم.", "كيف حالك؟"], "ar") == "مرحبا بكم. كيف حالك؟"


def test_quality_checks():
    assert repetition_loop("thank you thank you thank you thank you thank you")
    assert not repetition_loop("I think, I think we should ship it on Monday.")
    assert "dense_output" in quality_warnings("word " * 200, speech_seconds=2.0)
    assert quality_warnings("A normal sentence of dictation.", speech_seconds=2.0) == []


def test_language_helpers():
    assert normalize_language("auto") is None
    assert normalize_language("ar-SA") == "ar"
    with pytest.raises(ValueError):
        normalize_language("xx")
    assert detect_language_from_text("مرحبا، أريد حجز موعد يوم الثلاثاء") == "ar"
    assert detect_language_from_text("こんにちは、元気ですか") == "ja"
    assert detect_language_from_text("안녕하세요") == "ko"
    assert detect_language_from_text("Hello there") is None  # Latin script: not guessed
    assert text_direction("مرحبا Hello") == "rtl"
    assert text_direction("Invoice 42: مرحبا") == "ltr"


def test_continuous_speech_without_pauses_is_detected():
    assert audio.has_speech(speech_like(4.0))


def test_constant_hum_or_fan_noise_is_not_speech():
    t = np.arange(SR * 3) / SR
    hum = (0.1 * np.sin(2 * np.pi * 120 * t)).astype(np.float32)
    assert not audio.has_speech(hum)
    fan = (0.05 * np.random.default_rng(0).standard_normal(SR * 3)).astype(np.float32)
    assert not audio.has_speech(fan)
