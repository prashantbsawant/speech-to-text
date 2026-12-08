/**
 * The dictation state machine for one field:
 *
 *   idle -> requesting (mic permission) -> recording <-> paused
 *        -> uploading -> transcribing -> done (text inserted)  -> idle
 *                                     \-> error (retry / discard)
 *
 * Only one recording or transcription per field runs at a time, so a double
 * click cannot create duplicate requests. While a transcription runs the field
 * stays editable; the result goes where the cursor was if the text is
 * unchanged, otherwise it is appended.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { deleteJob, newRequestId, pollUntilDone, retryJob, startJob, uploadAudio } from "./client";
import { insertTranscript, removeInsertion, type Insertion } from "./insertText";
import { AudioRecorder } from "./recorder";
import { SttError, type TranscriptMode, type TranscriptionJob } from "./types";

export type Phase = "idle" | "requesting" | "recording" | "paused" | "uploading" | "transcribing" | "done" | "error";

export interface FieldBinding {
  getValue: () => string;
  setValue: (v: string) => void;
  getSelection: () => [number, number] | null;
  focus: (selection?: [number, number]) => void;
}

export interface DictationOptions {
  language: string;
  mode: TranscriptMode;
  context: string;
  maxDurationS: number;
  minDurationS: number;
  maxUploadMb: number;
}

interface LastResult {
  text: string;
  insertion: Insertion;
  job: TranscriptionJob;
  valueAfter: string;
}

export function useDictation(field: FieldBinding, opts: DictationOptions) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [elapsedMs, setElapsedMs] = useState(0);
  const [progress, setProgress] = useState(0);
  const [stage, setStage] = useState("");
  const [error, setError] = useState<SttError | null>(null);
  const [result, setResult] = useState<LastResult | null>(null);
  const [hasRecording, setHasRecording] = useState(false);

  const recorder = useRef<AudioRecorder | null>(null);
  const blob = useRef<Blob | null>(null);
  const jobId = useRef<string | null>(null);
  const requestId = useRef<string>("");
  const abort = useRef<AbortController | null>(null);
  const anchor = useRef<{ value: string; selection: [number, number] | null } | null>(null);
  const replaceTarget = useRef<LastResult | null>(null);
  const optsRef = useRef(opts);
  optsRef.current = opts;
  const busy = useRef(false);
  const uploaded = useRef(false);

  // Clock + auto-stop at the duration limit.
  useEffect(() => {
    if (phase !== "recording" && phase !== "paused") return;
    const id = window.setInterval(() => {
      const ms = recorder.current?.elapsedMs ?? 0;
      setElapsedMs(ms);
      if (ms >= optsRef.current.maxDurationS * 1000) void stopRef.current();
    }, 200);
    return () => window.clearInterval(id);
  }, [phase]);

  // Clean up if the component goes away mid-recording.
  useEffect(
    () => () => {
      recorder.current?.cancel();
      abort.current?.abort();
    },
    [],
  );

  const forgetServerJob = useCallback(() => {
    if (jobId.current) void deleteJob(jobId.current);
    jobId.current = null;
    uploaded.current = false;
  }, []);

  const applyTranscript = useCallback(
    (job: TranscriptionJob) => {
      const text = (job.transcript ?? "").trim();
      let current = field.getValue();
      // Re-record: replace the previous dictation if it is still untouched.
      const prev = replaceTarget.current;
      replaceTarget.current = null;
      let sel = anchor.current && anchor.current.value === current ? anchor.current.selection : null;
      if (prev && current === prev.valueAfter) {
        const without = removeInsertion(current, prev.insertion, prev.text);
        if (without !== null) {
          current = without;
          sel = [prev.insertion.start, prev.insertion.start];
        }
      }
      const ins = sel ? insertTranscript(current, text, sel[0], sel[1]) : insertTranscript(current, text);
      if (text) {
        field.setValue(ins.value);
        field.focus([ins.end, ins.end]);
      }
      setResult({ text, insertion: ins, job, valueAfter: ins.value });
    },
    [field],
  );

  const runTranscription = useCallback(
    async (audio: Blob) => {
      abort.current?.abort();
      const ctrl = new AbortController();
      abort.current = ctrl;
      setError(null);
      setProgress(0);
      try {
        let job: TranscriptionJob | null = null;
        if (jobId.current && uploaded.current) {
          // The server still has the audio: retry without uploading again.
          setPhase("transcribing");
          setStage("Retrying…");
          try {
            job = await retryJob(jobId.current, ctrl.signal);
          } catch (e) {
            if (!(e instanceof SttError && e.code === "not_retryable")) throw e;
            uploaded.current = false; // audio expired on the server; send it again
          }
        }
        if (!job) {
          setPhase("uploading");
          setStage("Uploading audio…");
          if (!jobId.current) {
            const o = optsRef.current;
            job = await startJob(o.language, o.mode, o.context, requestId.current, ctrl.signal);
            jobId.current = job.id;
          }
          job = await uploadAudio(jobId.current, audio, ctrl.signal, (f) => setProgress(f * 0.15));
          uploaded.current = true;
        }
        setPhase("transcribing");
        setStage("Converting speech to text…");
        job = await pollUntilDone(job.id, ctrl.signal, (j) => {
          setProgress(0.15 + 0.85 * j.progress);
          if (j.status === "queued") setStage("Waiting for the speech engine…");
          else if (j.chunks_total > 1) setStage(`Converting speech to text… (${j.chunks_done}/${j.chunks_total})`);
          else setStage("Converting speech to text…");
        });
        if (job.status !== "completed") {
          const e = job.error;
          throw new SttError(e?.code ?? "failed", e?.message ?? "Transcription failed.", job.can_retry);
        }
        applyTranscript(job);
        setPhase("done");
      } catch (e) {
        if ((e as Error).name === "AbortError") return;
        const err =
          e instanceof SttError ? e : new SttError("unknown", "Something went wrong. Please try again.", true);
        // The server lost the job (restart/expiry): a fresh job will be made on retry.
        if (err.code === "not_found") {
          jobId.current = null;
          uploaded.current = false;
          requestId.current = newRequestId();
          err.retryable = true;
        }
        setError(err);
        setPhase("error");
      } finally {
        busy.current = false;
      }
    },
    [applyTranscript],
  );

  const start = useCallback(
    async (opts2: { replacePrevious?: boolean } = {}) => {
      if (busy.current) return;
      busy.current = true;
      abort.current?.abort();
      replaceTarget.current = opts2.replacePrevious ? result : null;
      forgetServerJob(); // each recording gets its own job
      setResult(null);
      setError(null);
      setElapsedMs(0);
      blob.current = null;
      setHasRecording(false);
      anchor.current = { value: field.getValue(), selection: field.getSelection() };
      setPhase("requesting");
      const rec = new AudioRecorder();
      try {
        await rec.start();
      } catch (e) {
        busy.current = false;
        setError(e instanceof SttError ? e : new SttError("mic_error", "The microphone could not be started."));
        setPhase("error");
        return;
      }
      recorder.current = rec;
      requestId.current = newRequestId();
      setPhase("recording");
    },
    [field, forgetServerJob, result],
  );

  const pause = useCallback(() => {
    recorder.current?.pause();
    setPhase("paused");
  }, []);

  const resume = useCallback(() => {
    recorder.current?.resume();
    setPhase("recording");
  }, []);

  const stop = useCallback(async () => {
    const rec = recorder.current;
    if (!rec) return;
    recorder.current = null;
    const { blob: audio, durationMs } = await rec.stop();
    setElapsedMs(durationMs);
    const o = optsRef.current;
    if (durationMs < o.minDurationS * 1000 || audio.size === 0) {
      busy.current = false;
      setError(new SttError("too_short", "The recording was too short. Hold the mic a little longer.", false));
      setPhase("error");
      return;
    }
    if (audio.size > o.maxUploadMb * 1024 * 1024) {
      busy.current = false;
      setError(new SttError("too_large", "The recording is too large to upload.", false));
      setPhase("error");
      return;
    }
    blob.current = audio;
    setHasRecording(true);
    await runTranscription(audio);
  }, [runTranscription]);
  const stopRef = useRef(stop);
  stopRef.current = stop;

  /** Abandon the current recording or transcription; nothing is inserted. */
  const cancel = useCallback(() => {
    recorder.current?.cancel();
    recorder.current = null;
    abort.current?.abort();
    forgetServerJob();
    blob.current = null;
    setHasRecording(false);
    busy.current = false;
    replaceTarget.current = null;
    setPhase("idle");
    setError(null);
  }, [forgetServerJob]);

  const retry = useCallback(async () => {
    if (!blob.current || busy.current) return;
    busy.current = true;
    await runTranscription(blob.current);
  }, [runTranscription]);

  /** Delete the audio (locally and on the server). Inserted text stays in the field. */
  const deleteRecording = useCallback(() => {
    forgetServerJob();
    blob.current = null;
    setHasRecording(false);
    if (phase === "error") setPhase("idle");
  }, [forgetServerJob, phase]);

  /** Remove the text the last dictation inserted, if it has not been edited since. */
  const undoInsert = useCallback(() => {
    if (!result) return false;
    const current = field.getValue();
    if (current !== result.valueAfter) return false;
    const without = removeInsertion(current, result.insertion, result.text);
    if (without === null) return false;
    field.setValue(without);
    field.focus([result.insertion.start, result.insertion.start]);
    setResult(null);
    setPhase("idle");
    return true;
  }, [field, result]);

  const analyser = useCallback(() => recorder.current?.analyser, []);

  const dismiss = useCallback(() => {
    setPhase("idle");
    setError(null);
  }, []);

  return {
    phase,
    elapsedMs,
    progress,
    stage,
    error,
    result,
    hasRecording,
    analyser,
    canUndo: !!result && field.getValue() === result.valueAfter && !!result.text,
    start,
    pause,
    resume,
    stop,
    cancel,
    retry,
    deleteRecording,
    undoInsert,
    dismiss,
  };
}

export type Dictation = ReturnType<typeof useDictation>;
