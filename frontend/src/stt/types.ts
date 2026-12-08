export type TranscriptMode = "clean" | "verbatim";

export interface LanguageOption {
  code: string; // "auto" or ISO 639-1
  name: string;
  native: string;
  dir: "ltr" | "rtl" | "auto";
}

export interface SttConfig {
  languages: LanguageOption[];
  modes: { code: TranscriptMode; name: string; description: string }[];
  max_upload_mb: number;
  max_duration_s: number;
  min_duration_s: number;
  model: string;
}

export type JobStatus = "created" | "queued" | "processing" | "completed" | "failed" | "cancelled";

export interface TranscriptionJob {
  id: string;
  status: JobStatus;
  stage: string;
  progress: number;
  chunks_total: number;
  chunks_done: number;
  language: string;
  mode: TranscriptMode;
  duration_s: number | null;
  transcript: string | null;
  detected_language: string | null;
  direction: "ltr" | "rtl";
  warnings: string[];
  error: { code: string; message: string; retryable: boolean } | null;
  can_retry: boolean;
  audio_retained: boolean;
}

export class SttError extends Error {
  constructor(
    public code: string,
    message: string,
    public retryable = false,
  ) {
    super(message);
  }
}
