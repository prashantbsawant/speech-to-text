"""Measure transcription accuracy end-to-end against manually verified transcripts.

Each manifest line (JSON) describes one recording:

  {"audio": "clips/en_us_numbers.wav", "reference": "The invoice is $4,250 ...",
   "language": "en", "mode": "verbatim", "category": "numbers_dates_currency"}

`language` may be "auto". Paths are relative to the manifest. Recordings go
through the running service exactly like the browser's (start -> process ->
status), so the score covers decoding, chunking and the model.

  python -m eval.run_eval eval/manifest.jsonl --base-url http://localhost:8000 --out eval/report.md

Use verbatim references with mode "verbatim". For "clean" mode, the reference
should be the cleaned text a careful human would type (no fillers).
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx

from .wer import ErrorCounts, wer


def transcribe(client: httpx.Client, path: Path, language: str, mode: str, timeout: float) -> tuple[dict, float]:
    t0 = time.monotonic()
    job = client.post("/api/transcription/start", json={"language": language, "mode": mode}).raise_for_status().json()
    ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    with path.open("rb") as f:
        client.post(
            "/api/transcription/process", data={"id": job["id"]}, files={"audio": (path.name, f, ctype)}
        ).raise_for_status()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = client.get(f"/api/transcription/status/{job['id']}").raise_for_status().json()
        if status["status"] in ("completed", "failed", "cancelled"):
            client.delete(f"/api/transcription/{job['id']}")
            return status, time.monotonic() - t0
        time.sleep(0.25)
    raise TimeoutError(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--out", type=Path, default=None, help="write a Markdown report here")
    ap.add_argument("--json-out", type=Path, default=None, help="write per-clip results as JSON")
    ap.add_argument("--timeout", type=float, default=900)
    ap.add_argument("--max-wer", type=float, default=None, help="exit non-zero if overall WER exceeds this")
    args = ap.parse_args(argv)

    items = [json.loads(line) for line in args.manifest.read_text("utf-8").splitlines() if line.strip()]
    root = args.manifest.parent
    results = []
    by_cat: dict[str, ErrorCounts] = defaultdict(ErrorCounts)
    by_lang: dict[str, ErrorCounts] = defaultdict(ErrorCounts)
    total = ErrorCounts()
    with httpx.Client(base_url=args.base_url, headers={"X-Requested-With": "fetch"}, timeout=120) as client:
        for item in items:
            lang = item.get("language", "auto")
            score_lang = None if lang == "auto" else lang
            status, latency = transcribe(client, root / item["audio"], lang, item.get("mode", "verbatim"), args.timeout)
            hyp = status.get("transcript") or ""
            counts = wer(item["reference"], hyp, score_lang)
            raw = wer(item["reference"], hyp, score_lang, normalise=False)
            cat = item.get("category", "general")
            by_cat[cat] += counts
            by_lang[lang] += counts
            total += counts
            row = {
                **item, "hypothesis": hyp, "status": status["status"], "error": status.get("error"),
                "wer": round(counts.rate, 4), "raw_wer": round(raw.rate, 4), "subs": counts.substitutions,
                "dels": counts.deletions, "ins": counts.insertions, "latency_s": round(latency, 2),
                "duration_s": status.get("duration_s"), "warnings": status.get("warnings"),
            }  # fmt: skip
            results.append(row)
            print(f"{row['wer']:6.1%}  {latency:6.1f}s  {cat:<24} {item['audio']}", flush=True)

    lat = [r["latency_s"] for r in results]
    lines = [
        "# Transcription accuracy report", "",
        f"Clips: {len(results)} | Overall WER: **{total.rate:.2%}** "
        f"(S={total.substitutions}, D={total.deletions}, I={total.insertions}, N={total.reference_length})",
        f"Latency: median {statistics.median(lat):.1f}s, max {max(lat):.1f}s" if lat else "", "",
        "| Category | WER | Words |", "|---|---|---|",
        *[f"| {c} | {e.rate:.2%} | {e.reference_length} |" for c, e in sorted(by_cat.items())], "",
        "| Language | WER | Words |", "|---|---|---|",
        *[f"| {lang} | {e.rate:.2%} | {e.reference_length} |" for lang, e in sorted(by_lang.items())], "",
        "| Clip | Mode | WER | Raw WER | Latency | Hypothesis |", "|---|---|---|---|---|---|",
        *[f"| {r['audio']} | {r.get('mode', 'verbatim')} | {r['wer']:.1%} | {r['raw_wer']:.1%} | {r['latency_s']}s | "
          f"{(r['hypothesis'] or r['status']).replace('|', '/')[:120]} |" for r in results],
    ]  # fmt: skip
    report = "\n".join(lines) + "\n"
    print("\n" + report)
    if args.out:
        args.out.write_text(report, "utf-8")
    if args.json_out:
        args.json_out.write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf-8")
    if args.max_wer is not None and total.rate > args.max_wer:
        print(f"FAIL: WER {total.rate:.2%} > {args.max_wer:.2%}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
