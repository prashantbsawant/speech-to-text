"""Concurrent-users load test: N simulated users each dictate M recordings.

  python -m eval.load_test clip.wav --users 20 --requests 5 --base-url http://localhost:8000

Reports latency percentiles (upload complete -> transcript ready), failures, and
throughput. Watch /api/metrics and GPU utilisation while it runs.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time
from pathlib import Path

import httpx


async def one(client: httpx.AsyncClient, audio: bytes, name: str, mode: str) -> tuple[float, str]:
    job = (await client.post("/api/transcription/start", json={"language": "auto", "mode": mode})).raise_for_status().json()
    await client.post("/api/transcription/process", data={"id": job["id"]}, files={"audio": (name, audio)})
    t0 = time.monotonic()
    while True:
        s = (await client.get(f"/api/transcription/status/{job['id']}")).json()
        if s.get("status") in ("completed", "failed", "cancelled"):
            await client.delete(f"/api/transcription/{job['id']}")
            return time.monotonic() - t0, s["status"]
        await asyncio.sleep(0.25)


async def user(base: str, audio: bytes, name: str, n: int, mode: str, out: list) -> None:
    # Each simulated user has its own cookie jar, like a separate browser.
    async with httpx.AsyncClient(base_url=base, headers={"X-Requested-With": "fetch"}, timeout=600) as c:
        for _ in range(n):
            try:
                out.append(await one(c, audio, name, mode))
            except httpx.HTTPError as exc:
                out.append((0.0, f"error:{exc.__class__.__name__}"))


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("audio", type=Path)
    ap.add_argument("--users", type=int, default=10)
    ap.add_argument("--requests", type=int, default=3)
    ap.add_argument("--mode", default="clean")
    ap.add_argument("--base-url", default="http://localhost:8000")
    a = ap.parse_args()
    data = a.audio.read_bytes()
    results: list[tuple[float, str]] = []
    t0 = time.monotonic()
    await asyncio.gather(*(user(a.base_url, data, a.audio.name, a.requests, a.mode, results) for _ in range(a.users)))
    wall = time.monotonic() - t0
    ok = sorted(lat for lat, st in results if st == "completed")
    print(f"requests={len(results)} completed={len(ok)} failed={len(results) - len(ok)} wall={wall:.1f}s "
          f"throughput={len(ok) / wall:.2f}/s")  # fmt: skip
    if ok:
        q = statistics.quantiles(ok, n=100) if len(ok) > 1 else [ok[0]] * 99
        print(f"latency p50={q[49]:.2f}s p90={q[89]:.2f}s p99={q[98]:.2f}s max={ok[-1]:.2f}s")


if __name__ == "__main__":
    asyncio.run(main())
