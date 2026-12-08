/**
 * Microphone capture with pause/resume, an elapsed-time clock that excludes
 * pauses, and an AnalyserNode for the live waveform.
 */
import { SttError } from "./types";

const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"];

export function pickMimeType(): string | undefined {
  if (typeof MediaRecorder === "undefined") return undefined;
  return MIME_CANDIDATES.find((m) => MediaRecorder.isTypeSupported(m));
}

export function isRecordingSupported(): boolean {
  return typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined";
}

export function micErrorToSttError(e: unknown): SttError {
  const name = (e as DOMException)?.name;
  if (typeof window !== "undefined" && !window.isSecureContext)
    return new SttError("insecure", "Microphone access needs a secure (HTTPS) connection.");
  if (name === "NotAllowedError" || name === "SecurityError")
    return new SttError(
      "permission_denied",
      "Microphone access is blocked. Allow the microphone for this site in your browser settings, then try again.",
    );
  if (name === "NotFoundError" || name === "OverconstrainedError")
    return new SttError("no_microphone", "No microphone was found. Connect one and try again.");
  if (name === "NotReadableError")
    return new SttError("mic_busy", "The microphone is being used by another application.");
  return new SttError("mic_error", "The microphone could not be started.");
}

export class AudioRecorder {
  private stream?: MediaStream;
  private recorder?: MediaRecorder;
  private ctx?: AudioContext;
  private parts: Blob[] = [];
  private startedAt = 0;
  private accumulated = 0;
  analyser?: AnalyserNode;
  mimeType = "";

  get state(): RecordingState | "inactive" {
    return this.recorder?.state ?? "inactive";
  }

  /** Milliseconds recorded so far, excluding pauses. */
  get elapsedMs(): number {
    return this.accumulated + (this.recorder?.state === "recording" ? performance.now() - this.startedAt : 0);
  }

  async start(): Promise<void> {
    if (!isRecordingSupported()) throw new SttError("unsupported", "This browser cannot record audio.");
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch (e) {
      throw micErrorToSttError(e);
    }
    const mimeType = pickMimeType();
    // 64 kbps Opus is transparent for speech: ~29 MB per hour.
    this.recorder = new MediaRecorder(this.stream, { mimeType, audioBitsPerSecond: 64_000 });
    this.mimeType = this.recorder.mimeType || mimeType || "audio/webm";
    this.parts = [];
    this.recorder.ondataavailable = (e) => e.data.size > 0 && this.parts.push(e.data);

    try {
      const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      this.ctx = new Ctx();
      const source = this.ctx.createMediaStreamSource(this.stream);
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 1024;
      source.connect(this.analyser);
    } catch {
      this.analyser = undefined; // the waveform is optional; recording still works
    }

    this.recorder.start(1000); // gather data every second so long recordings stream into memory
    this.startedAt = performance.now();
    this.accumulated = 0;
  }

  pause(): void {
    if (this.recorder?.state !== "recording") return;
    this.recorder.pause();
    this.accumulated += performance.now() - this.startedAt;
  }

  resume(): void {
    if (this.recorder?.state !== "paused") return;
    this.recorder.resume();
    this.startedAt = performance.now();
  }

  /** Stop and return the recording. */
  stop(): Promise<{ blob: Blob; durationMs: number }> {
    const rec = this.recorder;
    const durationMs = this.elapsedMs;
    if (!rec || rec.state === "inactive") {
      this.release();
      return Promise.resolve({ blob: new Blob(this.parts, { type: this.mimeType }), durationMs });
    }
    return new Promise((resolve) => {
      rec.onstop = () => {
        const blob = new Blob(this.parts, { type: this.mimeType });
        this.release();
        resolve({ blob, durationMs });
      };
      rec.stop();
    });
  }

  /** Stop and throw the recording away. */
  cancel(): void {
    if (this.recorder && this.recorder.state !== "inactive") {
      this.recorder.onstop = null;
      this.recorder.stop();
    }
    this.parts = [];
    this.release();
  }

  private release(): void {
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ctx?.close().catch(() => {});
    this.stream = undefined;
    this.ctx = undefined;
    this.analyser = undefined;
  }
}
