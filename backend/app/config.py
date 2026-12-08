"""Application settings, read from environment variables (or a .env file).

Secrets (HF_TOKEN, STT_REMOTE_API_KEY, CHAT_API_KEY) live only here on the
server. They are never sent to the browser.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["production", "development", "test"] = "production"
    database_path: Path = Path("data/app.db")
    frontend_dist: Path = Path("../frontend/dist")
    cors_origins: list[str] = Field(default_factory=list)

    # --- Speech-to-text engine -------------------------------------------------
    # transformers: load Cohere Transcribe 2.0 in this process (GPU recommended).
    # openai_compatible: call a vLLM server / Hugging Face Inference Endpoint that
    #   runs Cohere Transcribe 2.0 and exposes POST /v1/audio/transcriptions.
    # fake: deterministic stub for automated tests only (refused outside APP_ENV=test).
    stt_engine: Literal["transformers", "openai_compatible", "fake"] = "openai_compatible"
    stt_model_id: str = "CohereLabs/cohere-transcribe-2.0"
    stt_device: str = "auto"  # "auto", "cuda", "cuda:0", "cpu"
    stt_dtype: Literal["auto", "bfloat16", "float16", "float32"] = "auto"
    stt_max_new_tokens: int = 448
    stt_batch_size: int = 8
    hf_token: SecretStr | None = None

    stt_remote_url: str = "http://localhost:8001"  # base URL, without /v1/...
    stt_remote_model: str = "CohereLabs/cohere-transcribe-2.0"
    stt_remote_api_key: SecretStr | None = None
    stt_remote_timeout_s: float = 120.0
    stt_remote_max_retries: int = 3
    # Form field names the inference server reads for the transcription mode.
    stt_remote_mode_field: str = "transcript_mode"

    # --- Limits ------------------------------------------------------------------
    stt_max_upload_mb: float = 50.0
    stt_max_duration_s: float = 60 * 60.0  # one hour
    stt_min_duration_s: float = 0.3
    stt_sync_threshold_s: float = 0.0  # reserved: all jobs are async (polling) today
    stt_chunk_target_s: float = 25.0
    stt_chunk_max_s: float = 30.0  # the model's window is ~35 s; stay below it
    stt_worker_concurrency: int = 2
    stt_max_queued_jobs: int = 200
    stt_job_ttl_s: int = 30 * 60  # finished jobs (and any leftover audio) are purged after this
    stt_temp_dir: Path | None = None
    stt_rate_limit_per_minute: int = 30

    # --- Optional chat assistant (OpenAI-compatible chat completions) -------------
    chat_api_url: str | None = None
    chat_api_key: SecretStr | None = None
    chat_model: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
