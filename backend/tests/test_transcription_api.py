import time

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.transcription.engines import create_engine
from app.transcription.engines.openai_compatible import OpenAICompatibleEngine

from .conftest import silence, utterance, wav_bytes, webm_bytes


def start(client, **kw):
    r = client.post("/api/transcription/start", json={"language": "auto", "mode": "clean", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def upload(client, job_id, data, ctype="audio/wav"):
    return client.post("/api/transcription/process", data={"id": job_id}, files={"audio": ("rec", data, ctype)})


def wait(client, job_id, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/transcription/status/{job_id}").json()
        if body["status"] in ("completed", "failed", "cancelled"):
            return body
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_config_lists_14_languages_plus_auto(client):
    cfg = client.get("/api/transcription/config").json()
    codes = [lang["code"] for lang in cfg["languages"]]
    assert codes[0] == "auto" and len(codes) == 15 and "ar" in codes and "en" in codes
    assert {m["code"] for m in cfg["modes"]} == {"clean", "verbatim"}


def test_full_flow_short_recording(client, engine, settings):
    job = start(client, language="en", mode="verbatim")
    assert job["status"] == "created"
    r = upload(client, job["id"], wav_bytes(utterance([("n", 0.5), ("s", 3), ("n", 0.5)])))
    assert r.status_code == 202 and r.json()["status"] == "queued"
    done = wait(client, job["id"])
    assert done["status"] == "completed", done
    assert done["transcript"] == "segment 4s verbatim"
    assert done["progress"] == 1 and done["chunks_total"] == 1
    assert engine.calls == [(1, "en", "verbatim")]
    # Audio is deleted once the transcript is ready.
    assert done["audio_retained"] is False
    assert list((settings.stt_temp_dir).rglob("*.upload")) == []


def test_long_recording_is_chunked_in_order(client, engine, tmp_path):
    pattern = []
    for _ in range(10):
        pattern += [("s", 8), ("n", 0.7)]
    job = start(client)
    upload(client, job["id"], webm_bytes(utterance(pattern), tmp_path), "audio/webm;codecs=opus")
    done = wait(client, job["id"])
    assert done["status"] == "completed", done
    assert done["chunks_total"] >= 3
    parts = done["transcript"].split(" clean")
    assert len([p for p in parts if p.strip()]) == done["chunks_total"]
    assert sum(n for n, _, _ in engine.calls) == done["chunks_total"]
    assert all(lang is None for _, lang, _ in engine.calls)  # auto-detect passes language=None


def test_silence_is_rejected_not_transcribed(client, engine):
    job = start(client)
    upload(client, job["id"], wav_bytes(silence(3)))
    done = wait(client, job["id"])
    assert done["status"] == "failed" and done["error"]["code"] == "no_speech"
    assert engine.calls == []


def test_unsupported_and_empty_uploads(client):
    job = start(client)
    r = upload(client, job["id"], b"<html>not audio</html>", "audio/webm")
    assert r.status_code == 415 and r.json()["detail"]["code"] == "unsupported_format"
    r = upload(client, job["id"], b"", "audio/webm")
    assert r.status_code == 400
    r = upload(client, job["id"], wav_bytes(silence(0.2)), "application/pdf")
    assert r.status_code == 415


def test_oversize_upload_rejected_before_reading(client):
    job = start(client)
    r = upload(client, job["id"], b"RIFF" + b"\0" * (6 * 1024 * 1024))
    assert r.status_code == 413


def test_duplicate_requests_do_not_transcribe_twice(client, engine):
    a = start(client, client_request_id="abc")
    b = start(client, client_request_id="abc")
    assert a["id"] == b["id"]
    data = wav_bytes(utterance([("s", 2)]))
    upload(client, a["id"], data)
    upload(client, a["id"], data)
    wait(client, a["id"])
    upload(client, a["id"], data)
    assert len(engine.calls) == 1


def test_retry_after_engine_failure_reuses_audio(client, engine):
    engine.fail_next = 1
    job = start(client)
    upload(client, job["id"], wav_bytes(utterance([("s", 2)])))
    failed = wait(client, job["id"])
    assert failed["status"] == "failed" and failed["can_retry"] and failed["audio_retained"]
    r = client.post("/api/transcription/process", data={"id": job["id"], "retry": "true"})
    assert r.status_code == 202
    assert wait(client, job["id"])["status"] == "completed"


def test_delete_cancels_and_removes(client, engine, settings):
    engine.delay_s = 0.5
    job = start(client)
    upload(client, job["id"], wav_bytes(utterance([("s", 2)])))
    assert client.delete(f"/api/transcription/{job['id']}").status_code == 204
    assert client.get(f"/api/transcription/status/{job['id']}").status_code == 404
    assert client.delete(f"/api/transcription/{job['id']}").status_code == 204
    time.sleep(0.7)
    assert list(settings.stt_temp_dir.rglob("*.upload")) == []


def test_jobs_are_private_to_the_client(settings, engine, client):
    job = start(client)
    other = TestClient(client.app, headers={"X-Requested-With": "fetch"})
    assert other.get(f"/api/transcription/status/{job['id']}").status_code == 404
    other.delete(f"/api/transcription/{job['id']}")
    assert client.get(f"/api/transcription/status/{job['id']}").status_code == 200


def test_csrf_header_required(client):
    r = client.post("/api/transcription/start", json={}, headers={"X-Requested-With": ""})
    assert r.status_code == 403


def test_invalid_language_and_mode(client):
    assert client.post("/api/transcription/start", json={"language": "xx"}).status_code == 422
    assert client.post("/api/transcription/start", json={"mode": "summary"}).status_code == 422


def test_expired_jobs_are_swept(client, settings):
    job = start(client)
    upload(client, job["id"], b"RIFF\0\0\0\0WAVEfmt " + b"\0" * 100)  # invalid but sniffable
    svc = client.app.state.stt
    assert svc.sweep(now=time.time() + settings.stt_job_ttl_s + 10) >= 1
    assert client.get(f"/api/transcription/status/{job['id']}").status_code == 404


def test_metrics_and_health(client):
    assert "stt_jobs_total" in client.get("/api/metrics").text
    assert client.get("/api/health").json()["stt"]["engine"] == "fake"


def test_fake_engine_refused_outside_tests():
    with pytest.raises(RuntimeError):
        create_engine(Settings(app_env="production", stt_engine="fake"))


@pytest.mark.asyncio
async def test_openai_compatible_engine_sends_mode_language_and_retries():
    seen = []

    def handler(request: httpx.Request):
        body = request.read()
        seen.append(body)
        if len(seen) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"text": " Hello world. "})

    s = Settings(stt_remote_url="http://gpu:8000", stt_remote_api_key="secret", stt_remote_max_retries=2)
    eng = OpenAICompatibleEngine(s, transport=httpx.MockTransport(handler))
    out = await eng.transcribe([np.zeros(16000, np.float32)], "ar", "verbatim")
    assert out == ["Hello world."]
    body = seen[-1]
    assert b'name="transcript_mode"\r\n\r\nverbatim' in body
    assert b'name="language"\r\n\r\nar' in body
    assert b'name="model"\r\n\r\nCohereLabs/cohere-transcribe-2.0' in body
    await eng.close()
