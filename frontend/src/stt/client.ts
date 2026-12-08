/**
 * Talks to the backend transcription API. It holds no secrets: the browser only
 * ever calls this app's own /api/transcription endpoints, and the server holds
 * the Hugging Face / inference credentials.
 *
 * Resilience:
 *  - uploads and status polls are retried with backoff on network errors and 5xx;
 *  - when the browser is offline we wait for it to come back instead of failing;
 *  - each recording carries a client_request_id, so a retried "start" never
 *    creates a second job and a re-sent upload is never transcribed twice;
 *  - if the server lost the job (restart, expiry) we start over with the audio
 *    we still hold in memory.
 */
import { SttError, type TranscriptMode, type TranscriptionJob } from "./types";

const BASE = "/api/transcription";
const HEADERS = { "X-Requested-With": "fetch" };

export interface TranscribeOptions {
  language: string;
  mode: TranscriptMode;
  context?: string;
  signal?: AbortSignal;
  onUploadProgress?: (fraction: number) => void;
  onStatus?: (job: TranscriptionJob) => void;
}

const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(t);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });

function waitForOnline(signal?: AbortSignal): Promise<void> {
  if (typeof navigator === "undefined" || navigator.onLine) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const done = () => {
      window.removeEventListener("online", done);
      resolve();
    };
    window.addEventListener("online", done);
    signal?.addEventListener("abort", () => {
      window.removeEventListener("online", done);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });
}

async function parseError(res: Response): Promise<SttError> {
  let detail: { code?: string; message?: string; retryable?: boolean } = {};
  try {
    const body = await res.json();
    detail = typeof body.detail === "object" && !Array.isArray(body.detail) ? body.detail : {};
  } catch {
    /* not JSON */
  }
  const retryable = detail.retryable ?? (res.status >= 500 || res.status === 429);
  return new SttError(detail.code ?? `http_${res.status}`, detail.message ?? defaultMessage(res.status), retryable);
}

function defaultMessage(status: number): string {
  if (status === 413) return "The recording is too large.";
  if (status === 415) return "This audio format is not supported.";
  if (status === 429) return "Too many requests. Please wait a moment and try again.";
  if (status >= 500) return "The transcription service is temporarily unavailable.";
  return "The transcription request failed.";
}

/** fetch with retries for network failures and retryable HTTP errors. */
async function request(url: string, init: RequestInit, signal?: AbortSignal, attempts = 4): Promise<Response> {
  let lastError: unknown;
  for (let i = 0; i < attempts; i++) {
    await waitForOnline(signal);
    try {
      const res = await fetch(url, { ...init, signal, credentials: "same-origin" });
      if (res.ok || res.status === 204) return res;
      const err = await parseError(res);
      if (!err.retryable || i === attempts - 1) throw err;
      lastError = err;
      const retryAfter = Number(res.headers.get("Retry-After"));
      await sleep(retryAfter > 0 ? Math.min(retryAfter, 30) * 1000 : 500 * 2 ** i, signal);
    } catch (e) {
      if (e instanceof SttError || (e as Error).name === "AbortError") throw e;
      lastError = e; // TypeError: network failure
      if (i === attempts - 1) break;
      await sleep(500 * 2 ** i, signal);
    }
  }
  if (lastError instanceof SttError) throw lastError;
  throw new SttError("network", "Connection problem. Check your internet connection and retry.", true);
}

function uploadWithProgress(
  form: FormData,
  signal: AbortSignal | undefined,
  onProgress?: (f: number) => void,
): Promise<TranscriptionJob> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${BASE}/process`);
    xhr.setRequestHeader("X-Requested-With", "fetch");
    xhr.withCredentials = true;
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
    xhr.onload = async () => {
      if (xhr.status >= 200 && xhr.status < 300) return resolve(JSON.parse(xhr.responseText));
      reject(await parseError(new Response(xhr.responseText, { status: xhr.status })));
    };
    xhr.onerror = () => reject(new TypeError("network"));
    xhr.onabort = () => reject(new DOMException("Aborted", "AbortError"));
    signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(form);
  });
}

export async function startJob(
  language: string,
  mode: TranscriptMode,
  context: string | undefined,
  clientRequestId: string,
  signal?: AbortSignal,
): Promise<TranscriptionJob> {
  const res = await request(
    `${BASE}/start`,
    {
      method: "POST",
      headers: { ...HEADERS, "Content-Type": "application/json" },
      body: JSON.stringify({ language, mode, context, client_request_id: clientRequestId }),
    },
    signal,
  );
  return res.json();
}

export async function uploadAudio(
  jobId: string,
  audio: Blob,
  signal?: AbortSignal,
  onProgress?: (f: number) => void,
): Promise<TranscriptionJob> {
  const ext = audio.type.includes("mp4") ? "m4a" : audio.type.includes("ogg") ? "ogg" : "webm";
  for (let i = 0; ; i++) {
    await waitForOnline(signal);
    const form = new FormData();
    form.append("id", jobId);
    form.append("audio", audio, `recording.${ext}`);
    try {
      return await uploadWithProgress(form, signal, onProgress);
    } catch (e) {
      if ((e as Error).name === "AbortError") throw e;
      const retryable = e instanceof SttError ? e.retryable : true;
      if (!retryable || i >= 3) {
        throw e instanceof SttError
          ? e
          : new SttError("network", "The upload was interrupted. Check your connection and retry.", true);
      }
      await sleep(800 * 2 ** i, signal);
    }
  }
}

export async function retryJob(jobId: string, signal?: AbortSignal): Promise<TranscriptionJob> {
  const form = new FormData();
  form.append("id", jobId);
  form.append("retry", "true");
  const res = await request(`${BASE}/process`, { method: "POST", headers: HEADERS, body: form }, signal);
  return res.json();
}

export async function getStatus(jobId: string, signal?: AbortSignal): Promise<TranscriptionJob> {
  const res = await request(`${BASE}/status/${encodeURIComponent(jobId)}`, { headers: HEADERS }, signal, 6);
  return res.json();
}

export async function deleteJob(jobId: string): Promise<void> {
  try {
    await fetch(`${BASE}/${encodeURIComponent(jobId)}`, {
      method: "DELETE",
      headers: HEADERS,
      credentials: "same-origin",
      keepalive: true,
    });
  } catch {
    /* best effort: the server also expires jobs on its own */
  }
}

export async function pollUntilDone(
  jobId: string,
  signal?: AbortSignal,
  onStatus?: (job: TranscriptionJob) => void,
): Promise<TranscriptionJob> {
  let delay = 400;
  for (;;) {
    const job = await getStatus(jobId, signal);
    onStatus?.(job);
    if (job.status === "completed" || job.status === "failed" || job.status === "cancelled") return job;
    await sleep(delay, signal);
    delay = Math.min(2000, delay * 1.3);
  }
}

export function newRequestId(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}
