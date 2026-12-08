# Workspace with AI Speech-to-Text (Cohere Transcribe 2.0)

A CRM-style workspace (enquiries, notes, customer interactions, tasks, meetings, messages and an assistant chat) in which **every text field can be dictated**. Speech recognition uses **Cohere Transcribe 2.0** ([`CohereLabs/cohere-transcribe-2.0`](https://huggingface.co/CohereLabs/cohere-transcribe-2.0)) and runs on your own GPU inference server. There is no browser speech API and no third-party transcription service.

```
Browser mic ─► MediaRecorder (Opus) ─► POST /api/transcription/process
                                         │  validate (size, signature) → private temp file
                                         ▼
                              async worker pool
                 decode (ffmpeg → 16 kHz mono) → reject silence → level conditioning
                 → split at pauses into ≤30 s chunks (no overlap, no gaps)
                 → Cohere Transcribe 2.0  (vLLM server · HF Inference Endpoint · in-process Transformers)
                 → join in order + quality checks → audio deleted
                                         ▼
Field ◄── text inserted at the cursor ◄── GET /api/transcription/status/{id}
```

| Part | Where |
|---|---|
| Reusable dictation components `<DictationInput>`, `<DictationTextarea>` | `frontend/src/stt/` |
| Recorder (pause/resume, timer, waveform), state machine, resilient API client | `frontend/src/stt/recorder.ts`, `useDictation.ts`, `client.ts` |
| Transcription API and job service | `backend/app/transcription/router.py`, `service.py` |
| Audio validation and preprocessing, chunking | `backend/app/transcription/audio.py`, `chunking.py` |
| Swappable model engines | `backend/app/transcription/engines/` |
| App records API (SQLite) | `backend/app/records/router.py`, `backend/app/db.py` |
| WER evaluation and load testing | `backend/eval/` |
| Deployment | `Dockerfile`, `Dockerfile.gpu`, `deploy/docker-compose.yml`, `.env.example` |

---

## Quick start (development)

Requirements: Python 3.11+, Node 20+, `ffmpeg` on the PATH, and a Cohere Transcribe 2.0 inference server (see [Deploying the model](#deploying-the-model)).

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp ../.env.example .env   # set STT_REMOTE_URL (and STT_REMOTE_API_KEY if your server needs one)
uvicorn app.main:app --reload --port 8000
```

```bash
cd frontend
npm install
npm run dev               # http://localhost:5173, proxies /api to :8000
```

The microphone only works on `https://` or `http://localhost`.

## Production

```bash
cp .env.example .env      # set HF_TOKEN
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
```

This starts the app on port 8000 and Cohere Transcribe on vLLM (1 NVIDIA GPU). Put a TLS-terminating reverse proxy in front of port 8000. The API serves the built frontend from the same origin, so no CORS setup is needed.

---

### Frontend on Vercel

Vercel hosts the web UI and forwards `/api/*` to the backend, which runs elsewhere as a Docker container (Render, Fly.io, Railway or a VM; see `Dockerfile`). The model runs on its own GPU server (see [Deploying the model](#deploying-the-model)). Vercel can host neither the GPU model nor this backend: the backend keeps jobs in memory, runs background workers and uses ffmpeg and temporary files.

1. Deploy the backend and note its HTTPS URL, for example `https://api.example.com`. Leave `CORS_ORIGINS` empty: the browser only talks to the Vercel domain, so cookies stay first-party.
2. Write the Vercel config with that URL, then commit it:
   ```bash
   cd frontend && BACKEND_URL=https://api.example.com node scripts/vercel-config.mjs
   ```
   This creates `frontend/vercel.json` with the Vite build settings, the `/api/*` proxy, an SPA fallback, and security headers (including `Permissions-Policy: microphone=(self)`).
3. In Vercel, choose **Add New → Project**, import this repository, and set **Root Directory** to `frontend`. No environment variables are needed: all secrets stay on the backend. Or, from your own machine: `cd frontend && npx vercel --prod`.
4. Open the Vercel URL. `/api/health` should return the backend's health JSON.

Vercel serves the site over HTTPS, which the microphone requires. Uploads go through Vercel's proxy to the backend, so keep `STT_MAX_UPLOAD_MB` within what your Vercel plan's proxy accepts.

---

## Deploying the model

The backend talks to the model through an engine interface (`engines/base.py`). Pick one engine with `STT_ENGINE`.

### Option A: vLLM (recommended for concurrent users), `STT_ENGINE=openai_compatible`

vLLM batches requests from many users on one GPU. Cohere publishes a vLLM-ready checkpoint, [`CohereLabs/cohere-transcribe-2.0-vllm`](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-vllm), and the vLLM image `vllm/vllm-openai:cohere-asr-v2`. Both are used in `deploy/docker-compose.yml`. The server exposes the OpenAI-compatible `POST /v1/audio/transcriptions`. The backend sends each chunk as 16 kHz WAV with `model`, `language` (omitted for auto-detect), `temperature=0` and `transcript_mode=clean|verbatim`.

```bash
docker run --gpus all -p 8001:8001 -e HF_TOKEN=... vllm/vllm-openai:cohere-asr-v2 \
  --model CohereLabs/cohere-transcribe-2.0-vllm --served-model-name CohereLabs/cohere-transcribe-2.0 \
  --trust-remote-code --port 8001
```

Before going live, check the serving flags against the current model card. If your server reads the mode from a different form field, set `STT_REMOTE_MODE_FIELD`.

### Option B: Hugging Face Inference Endpoints, `STT_ENGINE=openai_compatible`

Create a dedicated endpoint with a **custom container**: image `vllm/vllm-openai:cohere-asr-v2`, with the same arguments as above and port 8001 (or the endpoint's port). Then set:

```
STT_REMOTE_URL=https://<your-endpoint>.endpoints.huggingface.cloud
STT_REMOTE_API_KEY=hf_...        # a token with access to the endpoint
```

### Option C: in-process Transformers, `STT_ENGINE=transformers`

The model loads inside the API process, following the model card's Transformers usage (`AutoProcessor`, `AutoModelForSpeechSeq2Seq` and `processor.apply_transcription_request(audio, language=..., transcript_mode=...)`). Build with `Dockerfile.gpu`, or run `pip install -r requirements-gpu.txt`. At the time of writing, Cohere Transcribe 2.0 support was on the Transformers main branch, so that is what the file installs. Pin a release once one includes it. The model loads in the background at startup, and `/api/health` reports `ready: true` once it is loaded.

Scaling: one model copy per GPU process. Use Option A for many concurrent users.

### Swapping or upgrading the model

Implement `TranscriptionEngine.transcribe(segments, language, mode) -> list[str]` in a new module, register it in `engines/__init__.py`, and select it with `STT_ENGINE`. For a newer Cohere checkpoint, changing `STT_MODEL_ID` / `STT_REMOTE_MODEL` is usually enough.

---

## Using the dictation component in a form

```tsx
import { DictationInput, DictationTextarea } from "./stt";

<DictationInput label="Subject" value={subject} onValueChange={setSubject} context="crm.enquiry.subject" />
<DictationTextarea label="Meeting notes" value={notes} onValueChange={setNotes}
                   context="meeting.notes" defaultMode="verbatim" rows={8} />
<DictationInput type="search" compact value={q} onValueChange={setQ} context="global.search"
                onDictated={(_text, value) => runSearch(value)} />
```

- These are drop-in replacements for `<input>` / `<textarea>`, and every other prop passes through. Dictated text arrives through `onValueChange`, the same path as typed text, so the form's existing validation, save and submit logic needs no changes.
- `context` names the field. Each field remembers the user's mode choice separately.
- `defaultMode` is `"clean"` unless you pass something else. The app uses `"verbatim"` for meeting notes and customer-interaction summaries.
- Wrap the app once in `<SpeechToTextProvider>`. It loads the supported languages and limits from the server and remembers the user's language choice.

**Behaviour:** click the mic. The browser asks for permission once. The panel then shows "Listening", a timer, a live waveform, and Pause/Resume, Cancel (or Esc) and Done. The mic itself turns into a stop button. On stop, the audio uploads and the panel shows "Converting speech to text…" with a progress bar (and a chunk count for long recordings). The text goes in at the cursor, or replaces the selection. It is appended instead if the user has edited the field in the meantime. The user can keep typing while transcription runs. Afterwards the panel offers **Undo**, **Re-record** (replaces the dictated text) and **Delete recording**. On failure it shows a plain-language message with **Retry** (no re-upload needed), **Record again** and **Delete recording**. Every field uses `dir="auto"`, so Arabic renders right-to-left.

Fields wired up in this app: global search, enquiry search, enquiry customer name / email / phone / subject / description, enquiry notes, interaction summary / outcome, task title / description / comments, meeting title / attendees / notes / summary / action items, message to / subject / body, and the assistant chat input.

---

## API

All mutating requests must send `X-Requested-With: fetch` (CSRF guard). Jobs belong to the browser that created them (HttpOnly client cookie; see [Security](#security-and-privacy)).

| Method & path | Purpose |
|---|---|
| `POST /api/transcription/start` | `{language: "auto"\|"en"\|"ar"\|…, mode: "clean"\|"verbatim", context?, client_request_id?}` → job (`201`). The same `client_request_id` returns the same job. |
| `POST /api/transcription/process` | multipart `id`, `audio` → `202` and the job is queued. Sending the same audio again for a queued, running or finished job does nothing. `id` + `retry=true` re-runs a failed job using the audio already on the server. |
| `GET /api/transcription/status/{id}` | `status` (`created/queued/processing/completed/failed/cancelled`), `progress`, `chunks_done/total`, `transcript`, `detected_language`, `direction`, `warnings`, `error {code, message, retryable}` |
| `DELETE /api/transcription/{id}` | Cancels the job and deletes its audio and transcript (`204`, safe to repeat). |
| `GET /api/transcription/config` | Languages, modes, limits |
| `GET /api/health`, `GET /api/metrics` | Model readiness and queue depth; Prometheus metrics |

Error codes users may see: `unsupported_format`, `too_large`, `too_long`, `too_short`, `empty_audio`, `no_speech`, `decode_failed`, `engine_error` (retryable), `busy` (retryable), `rate_limited`.

## Languages and modes

All 14 of the model's languages are available: English, Arabic, French, German, Spanish, Italian, Portuguese, Dutch, Polish, Greek, Chinese (Mandarin), Japanese, Korean and Vietnamese. **Auto** (the default) sends `language=None`, and the model identifies the language itself. The model does not return a language label. The UI shows the detected language when the script makes it certain (Arabic, Greek, Korean, Japanese, Chinese). It does not guess between Latin-script languages. If a user always speaks one language, choosing it explicitly is slightly more reliable than Auto.

**Clean** and **Verbatim** are the model's own `transcript_mode` options. Clean drops fillers and false starts; Verbatim keeps everything. The service never rewrites, summarises or "improves" the model's output. Post-processing only tidies whitespace, joins chunks in order and raises review warnings. AI text enhancement, such as the assistant chat, is a separate step the user starts explicitly.

## Accuracy safeguards

- **Model-native input:** audio is decoded to 16 kHz mono and conditioned only lightly: DC removal, a 60 Hz high-pass, and level normalisation capped at +24 dB. Aggressive denoising is avoided because it removes speech detail. The browser captures with its own echo cancellation and noise suppression, at 64 kbps Opus.
- **No invented words on silence:** recordings without speech are rejected (`no_speech`), and silent chunks inside long recordings are never sent to the model. ASR models tend to hallucinate when given silence.
- **Long recordings:** cuts are placed at the quietest 300 ms stretch between 15 s and 30 s, inside the model's ~35 s window. Chunks are contiguous and non-overlapping, so every sample is transcribed exactly once (no gaps, no duplicates) and words are not split. The tests verify this.
- **Deterministic decoding:** greedy decoding, temperature 0.
- **Review prompts:** the UI flags decoder repetition loops, text far denser than the speech, and very noisy or quiet audio as "please review". The text is never silently changed.
- **Numbers, dates, currencies, emails, names and punctuation** come straight from the model, which outputs punctuated, cased text.

## Security and privacy

- The Hugging Face token and inference credentials exist **only** in the server's environment (`.env`, never committed). The browser only calls this app's `/api/...` endpoints.
- Uploads are capped by `Content-Length` before the body is read, streamed to a `0600` file in a private `0700` temp directory, checked by file signature (WebM, Ogg, WAV, MP4/M4A, MP3, FLAC) as well as MIME type, and decoded under a hard duration cap.
- **Audio is never stored permanently.** It is deleted when the transcript is ready, when the user deletes the job, or on expiry (`STT_JOB_TTL_S`, default 30 min). A sweeper also removes orphaned files. A failed job keeps its audio until expiry, only so that Retry works.
- Jobs are scoped to a random HttpOnly, SameSite=Strict client cookie, and IDs are 128-bit random values. Mutating calls require the `X-Requested-With` header. Per-client rate limiting applies. `Permissions-Policy: microphone=(self)`.
- **Authentication:** this application had no user accounts, so none was added. When you add login, return the user ID from `security.client_id()`, and all transcription endpoints become per-user.

## Scaling, reliability and monitoring

- Transcription runs asynchronously in a bounded worker pool (`STT_WORKER_CONCURRENCY`). The queue is bounded (`STT_MAX_QUEUED_JOBS`); when it is full the API returns `503` + `Retry-After`, and the client backs off.
- The browser client retries network failures and 5xx/429 with backoff, waits for the connection to return when offline, and keeps the recording in memory for Retry. If the server lost a job (restart or expiry), Retry makes a new one.
- Job state lives in the API process: run **one API process** and scale the **GPU inference tier** (vLLM replicas behind a load balancer). To run several API replicas, move the job store and rate limiter to Redis and use shared temp storage. Both are small classes in `service.py` and `security.py`.
- `GET /api/metrics` (Prometheus): `stt_jobs_total{outcome,mode,language}`, `stt_failures_total{code}`, `stt_job_latency_seconds`, `stt_inference_seconds`, `stt_real_time_factor`, `stt_audio_seconds_total`, `stt_queue_depth`, `stt_jobs_in_progress`, plus process CPU and memory. `/api/health` includes GPU memory for the Transformers engine. vLLM exposes its own `/metrics` (GPU KV cache, batch sizes).

## Configuration

See `.env.example` for every setting. The main ones:

| Variable | Default | |
|---|---|---|
| `STT_ENGINE` | `openai_compatible` | `openai_compatible` \| `transformers` (`fake` is refused unless `APP_ENV=test`) |
| `STT_REMOTE_URL` / `STT_REMOTE_API_KEY` | `http://localhost:8001` / – | vLLM or Inference Endpoint |
| `STT_MODEL_ID`, `HF_TOKEN` | `CohereLabs/cohere-transcribe-2.0` | In-process engine |
| `STT_MAX_UPLOAD_MB` / `STT_MAX_DURATION_S` | 50 / 3600 | Upload limits (the UI auto-stops at the duration limit) |
| `STT_JOB_TTL_S` | 1800 | Maximum lifetime of any audio and job |
| `STT_CHUNK_TARGET_S` / `STT_CHUNK_MAX_S` | 25 / 30 | Long-form chunking |

---

## Testing

```bash
cd backend && pytest -q                 # 35 tests: audio, chunking, API, security, engine client, WER
cd frontend && npm test                 # 14 tests: text insertion/undo, API client retries and polling
cd frontend && npm run build            # type-check + production build
```

**End-to-end in a real browser.** `frontend/e2e/dictation.e2e.mjs` drives Chromium with a fake microphone. It covers record → pause/resume (timer frozen) → stop → text inserted → saved through the page's own form; cancel; undo; re-record; delete recording; a dropped upload and a 503 during polling (recovered automatically); a server error with Retry; Arabic selection and RTL rendering; and a phone-sized viewport. CI runs it against the test engine. Against a real model deployment:

```bash
E2E_AUDIO=real_speech.wav E2E_EXPECT="a phrase in it" E2E_BASE_URL=https://staging.example.com node e2e/dictation.e2e.mjs
```

### Accuracy (WER) evaluation

`backend/eval/run_eval.py` sends recordings through the running service, the same way the browser does, and scores them against manually verified transcripts. It reports WER (substitutions, deletions, insertions) per category, per language and per clip, plus latency. Normalisation ignores case, punctuation and Arabic diacritics and letter variants. Chinese and Japanese are scored by character (CER).

```bash
cd backend
python -m eval.run_eval eval/manifest.jsonl --base-url http://localhost:8000 --out eval/report.md --max-wer 0.10
python -m eval.load_test some_clip.wav --users 20 --requests 5        # concurrency / latency
```

`eval/manifest.example.jsonl` lists the required test set, one or more clips per category: short and long recordings; US, British, Indian and Gulf-accented English; fast speech; pauses and interruptions; background noise; multiple speakers; business terminology; numbers, dates and currency; Arabic (fixed language and auto-detect); and mixed Arabic/English. Record these with your own users and microphones, transcribe them by hand, and run the evaluation on every model or config change. Use verbatim references for verbatim mode and cleaned references for clean mode.

### What has and hasn't been verified

Verified in development: the whole pipeline, all API behaviour, the browser UI end-to-end (real Chromium, fake microphone, a test engine in place of the model), the vLLM client's request format and retries (against a mocked server), and the WER and load tools.

**Not yet verified: transcription by the actual model.** The development environment had no GPU and no network access to Hugging Face, so Cohere Transcribe 2.0 itself was not run, and no WER figures exist yet. Before release:

1. Deploy the model (Option A or B), set `STT_REMOTE_URL`, and confirm `/api/health` reports `ready: true`.
2. Run the end-to-end script with a real speech WAV (`E2E_AUDIO`, `E2E_EXPECT`).
3. Build the evaluation set above and run `eval/run_eval.py`. Pay particular attention to the Arabic, mixed-language and noisy categories.
4. Confirm the server honours `transcript_mode` by comparing clean and verbatim output on a clip with fillers ("um, so, I I think…"). If it doesn't, set `STT_REMOTE_MODE_FIELD` to match your server.
5. Run `eval/load_test.py` at your expected peak concurrency, and size GPU replicas from `stt_real_time_factor` and the latency percentiles.

## App modules (for reference)

The records API (`/api/enquiries`, `/notes`, `/interactions`, `/tasks`, `/comments`, `/meetings`, `/messages`, `/chat`, `/search`) is a small FastAPI + SQLite service (`DATABASE_PATH`). Messages are saved as drafts or to an outbox; no mail transport is configured. The assistant chat stores messages and, if `CHAT_API_URL` points at an OpenAI-compatible chat model, gets replies from it. Otherwise it says that no assistant is configured.
