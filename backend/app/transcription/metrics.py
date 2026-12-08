"""Prometheus metrics for latency, failures and load. Exposed at GET /api/metrics."""

from prometheus_client import Counter, Gauge, Histogram

JOBS = Counter("stt_jobs_total", "Transcription jobs by final outcome", ["outcome", "mode", "language"])
FAILURES = Counter("stt_failures_total", "Transcription failures by error code", ["code"])
JOB_LATENCY = Histogram(
    "stt_job_latency_seconds",
    "Upload-complete to transcript-ready time",
    buckets=(0.5, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 300, 600),
)
INFERENCE_LATENCY = Histogram(
    "stt_inference_seconds",
    "Time spent in the speech model per batch of chunks",
    buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64),
)
REAL_TIME_FACTOR = Histogram(
    "stt_real_time_factor",
    "Processing time divided by audio duration (lower is faster)",
    buckets=(0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2),
)
AUDIO_SECONDS = Counter("stt_audio_seconds_total", "Seconds of audio transcribed")
QUEUE_DEPTH = Gauge("stt_queue_depth", "Jobs waiting for a worker")
ACTIVE = Gauge("stt_jobs_in_progress", "Jobs currently being transcribed")
