/**
 * Drop-in replacements for <input> and <textarea> with a microphone button.
 *
 *   <DictationInput value={v} onValueChange={setV} context="task.title" />
 *   <DictationTextarea value={v} onValueChange={setV} context="meeting.notes" defaultMode="verbatim" />
 *
 * Text is written through `onValueChange`, the same path as typing, so the
 * host form's own validation, save and submit flow handles dictated text with
 * no extra wiring.
 */
import {
  forwardRef,
  useCallback,
  useEffect,
  useId,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type InputHTMLAttributes,
  type ReactNode,
  type TextareaHTMLAttributes,
} from "react";
import { countWords } from "./insertText";
import { isRecordingSupported } from "./recorder";
import { useSttSettings } from "./SpeechToTextProvider";
import type { TranscriptMode } from "./types";
import { useDictation, type FieldBinding } from "./useDictation";
import { Waveform } from "./Waveform";
import { AlertIcon, CheckIcon, CloseIcon, MicIcon, PauseIcon, PlayIcon, SettingsIcon, StopIcon } from "./icons";

interface DictationProps {
  value: string;
  onValueChange: (value: string) => void;
  /** Identifies the field for analytics and per-field mode preferences, e.g. "crm.enquiry.description". */
  context: string;
  /** Clean for ordinary text entry (default); verbatim for meeting notes and records. */
  defaultMode?: TranscriptMode;
  /** Hide the language / mode menu (e.g. very small search boxes). */
  compact?: boolean;
  dictationDisabled?: boolean;
  /** Called after dictated text is inserted, e.g. to run a search. */
  onDictated?: (text: string, fieldValue: string) => void;
  /** Visible label. Rendered as a <label for> outside the controls so the field's accessible name stays clean. */
  label?: ReactNode;
  /** Class for the wrapper when `label` is used (e.g. grid placement). */
  wrapperClassName?: string;
}

type El = HTMLInputElement | HTMLTextAreaElement;

const fmt = (ms: number) => {
  const s = Math.floor(ms / 1000);
  const h = Math.floor(s / 3600);
  const mm = String(Math.floor((s % 3600) / 60)).padStart(h ? 2 : 1, "0");
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
};

const WARNING_TEXT: Record<string, string> = {
  low_audio_quality: "The audio was noisy or quiet. Please check the text.",
  repetition: "Some words repeat unusually. Please check that part.",
  dense_output: "Some text may not match the audio. Please review it.",
  no_words_recognised: "No words were recognised in the recording.",
};

function useDictationUI(
  elRef: React.RefObject<El | null>,
  props: DictationProps,
) {
  const { config, language, setLanguage, modeFor, setModeFor } = useSttSettings();
  const mode = modeFor(props.context, props.defaultMode ?? "clean");
  const valueRef = useRef(props.value);
  valueRef.current = props.value;
  const onChangeRef = useRef(props.onValueChange);
  onChangeRef.current = props.onValueChange;

  const binding: FieldBinding = useMemo(
    () => ({
      getValue: () => valueRef.current,
      setValue: (v) => {
        valueRef.current = v;
        onChangeRef.current(v);
      },
      getSelection: () => {
        const el = elRef.current;
        if (!el || document.activeElement !== el || el.selectionStart == null) return null;
        return [el.selectionStart, el.selectionEnd ?? el.selectionStart];
      },
      focus: (sel) => {
        requestAnimationFrame(() => {
          const el = elRef.current;
          if (!el) return;
          el.focus({ preventScroll: true });
          if (sel) {
            try {
              el.setSelectionRange(sel[0], sel[1]);
            } catch {
              /* some input types don't support selection */
            }
          }
        });
      },
    }),
    [elRef],
  );

  const d = useDictation(binding, {
    language,
    mode,
    context: props.context,
    maxDurationS: config.max_duration_s,
    minDurationS: config.min_duration_s,
    maxUploadMb: config.max_upload_mb,
  });

  const onDictatedRef = useRef(props.onDictated);
  onDictatedRef.current = props.onDictated;
  useEffect(() => {
    if (d.phase === "done" && d.result?.text) onDictatedRef.current?.(d.result.text, d.result.valueAfter);
  }, [d.phase, d.result]);

  // The success panel tidies itself away; the audio is released with it.
  const { phase, deleteRecording, dismiss } = d;
  useEffect(() => {
    if (phase !== "done") return;
    const t = window.setTimeout(() => {
      deleteRecording();
      dismiss();
    }, 15000);
    return () => window.clearTimeout(t);
  }, [phase, deleteRecording, dismiss]);

  return { d, mode, setMode: (m: TranscriptMode) => setModeFor(props.context, m), language, setLanguage, config };
}

function Controls({
  ui,
  props,
  multiline,
}: {
  ui: ReturnType<typeof useDictationUI>;
  props: DictationProps;
  multiline: boolean;
}) {
  const { d, mode, setMode, language, setLanguage, config } = ui;
  const [menuOpen, setMenuOpen] = useState(false);
  const menuId = useId();
  const supported = useMemo(isRecordingSupported, []);
  const active = d.phase === "recording" || d.phase === "paused";
  const working = d.phase === "uploading" || d.phase === "transcribing" || d.phase === "requesting";
  const langLabel = language === "auto" ? "Auto" : language.toUpperCase();

  useEffect(() => {
    if (!active) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && d.cancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active, d]);

  const micClick = () => {
    if (active) void d.stop();
    else if (!working) void d.start();
  };

  if (!supported || props.dictationDisabled) return null;
  const detected =
    d.result?.job.detected_language && language === "auto"
      ? config.languages.find((l) => l.code === d.result?.job.detected_language)?.name
      : null;

  return (
    <>
      <div className={`stt-buttons ${multiline ? "stt-buttons--multiline" : ""}`}>
        {!props.compact && !active && !working && (
          <button
            type="button"
            className="stt-lang"
            aria-haspopup="dialog"
            aria-expanded={menuOpen}
            aria-controls={menuId}
            title="Dictation language and mode"
            onClick={() => setMenuOpen((o) => !o)}
          >
            {langLabel}
            <SettingsIcon />
          </button>
        )}
        <button
          type="button"
          className={`stt-mic ${active ? "stt-mic--active" : ""} ${working ? "stt-mic--busy" : ""}`}
          onClick={micClick}
          disabled={working}
          aria-label={active ? "Stop recording and transcribe" : working ? "Transcribing" : "Dictate with your voice"}
          title={active ? "Stop and transcribe" : "Dictate"}
          aria-pressed={active}
        >
          {active ? <StopIcon /> : working ? <span className="stt-spinner" /> : <MicIcon />}
        </button>
      </div>

      {menuOpen && (
        <div className="stt-menu" id={menuId} role="dialog" aria-label="Dictation settings">
          <label>
            <span>Language</span>
            <select value={language} onChange={(e) => setLanguage(e.target.value)}>
              {config.languages.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.code === "auto" ? l.name : `${l.name} — ${l.native}`}
                </option>
              ))}
            </select>
          </label>
          <fieldset>
            <legend>Mode</legend>
            {config.modes.map((m) => (
              <label key={m.code} className="stt-radio">
                <input type="radio" name={`${menuId}-mode`} checked={mode === m.code} onChange={() => setMode(m.code)} />
                <span>
                  <strong>{m.name}</strong> <small>{m.description}</small>
                </span>
              </label>
            ))}
          </fieldset>
          <button type="button" className="btn btn-small" onClick={() => setMenuOpen(false)}>
            Done
          </button>
        </div>
      )}

      {d.phase !== "idle" && (
        <div className={`stt-panel stt-panel--${d.phase}`} role="status" aria-live="polite">
          {d.phase === "requesting" && <span className="stt-msg">Waiting for microphone permission…</span>}

          {active && (
            <>
              <span className={`stt-rec-dot ${d.phase === "paused" ? "is-paused" : ""}`} aria-hidden="true" />
              <span className="stt-msg stt-msg--strong">{d.phase === "paused" ? "Paused" : "Listening"}</span>
              <span className="stt-timer" aria-label="Recording duration">{fmt(d.elapsedMs)}</span>
              <Waveform getAnalyser={d.analyser} active={d.phase === "recording"} />
              <div className="stt-actions">
                {d.phase === "recording" ? (
                  <button type="button" className="icon-btn" onClick={d.pause} aria-label="Pause recording" title="Pause">
                    <PauseIcon />
                  </button>
                ) : (
                  <button type="button" className="icon-btn" onClick={d.resume} aria-label="Resume recording" title="Resume">
                    <PlayIcon />
                  </button>
                )}
                <button type="button" className="icon-btn" onClick={d.cancel} aria-label="Cancel recording" title="Cancel (Esc)">
                  <CloseIcon />
                </button>
                <button type="button" className="btn btn-small btn-primary" onClick={() => void d.stop()}>
                  Done
                </button>
              </div>
            </>
          )}

          {(d.phase === "uploading" || d.phase === "transcribing") && (
            <>
              <span className="stt-spinner" aria-hidden="true" />
              <span className="stt-msg">{d.stage}</span>
              <div className="stt-progress" role="progressbar" aria-valuemin={0} aria-valuemax={100}
                   aria-valuenow={Math.round(d.progress * 100)}>
                <div style={{ width: `${Math.max(4, d.progress * 100)}%` }} />
              </div>
              <div className="stt-actions">
                <button type="button" className="btn btn-small btn-ghost" onClick={d.cancel}>
                  Cancel
                </button>
              </div>
            </>
          )}

          {d.phase === "done" && d.result && (
            <>
              <span className="stt-ok" aria-hidden="true"><CheckIcon /></span>
              <span className="stt-msg">
                {d.result.text
                  ? `Added ${countWords(d.result.text)} word${countWords(d.result.text) === 1 ? "" : "s"}`
                  : "No words recognised"}
                {detected ? ` · ${detected}` : ""}
                {d.result.job.warnings.filter((w) => WARNING_TEXT[w]).map((w) => (
                  <small key={w} className="stt-warning">{WARNING_TEXT[w]}</small>
                ))}
              </span>
              <div className="stt-actions">
                {d.canUndo && (
                  <button type="button" className="btn btn-small btn-ghost" onClick={d.undoInsert}>Undo</button>
                )}
                <button type="button" className="btn btn-small btn-ghost" onClick={() => void d.start({ replacePrevious: true })}>
                  Re-record
                </button>
                {d.hasRecording && (
                  <button type="button" className="btn btn-small btn-ghost" onClick={d.deleteRecording}>
                    Delete recording
                  </button>
                )}
                <button type="button" className="icon-btn" aria-label="Close" onClick={() => { d.deleteRecording(); d.dismiss(); }}>
                  <CloseIcon />
                </button>
              </div>
            </>
          )}

          {d.phase === "error" && d.error && (
            <>
              <span className="stt-err" aria-hidden="true"><AlertIcon /></span>
              <span className="stt-msg" role="alert">{d.error.message}</span>
              <div className="stt-actions">
                {d.error.retryable && d.hasRecording && (
                  <button type="button" className="btn btn-small btn-primary" onClick={() => void d.retry()}>Retry</button>
                )}
                <button type="button" className="btn btn-small btn-ghost" onClick={() => void d.start()}>
                  Record again
                </button>
                {d.hasRecording && (
                  <button type="button" className="btn btn-small btn-ghost" onClick={d.deleteRecording}>Delete recording</button>
                )}
                <button type="button" className="icon-btn" aria-label="Dismiss" onClick={d.cancel}>
                  <CloseIcon />
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </>
  );
}

type InputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange"> & DictationProps;
type TextareaProps = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "value" | "onChange"> & DictationProps;

function split<T extends DictationProps>(p: T) {
  const { value, onValueChange, context, defaultMode, compact, dictationDisabled, onDictated, label, wrapperClassName, ...rest } = p;
  return [{ value, onValueChange, context, defaultMode, compact, dictationDisabled, onDictated, label, wrapperClassName }, rest] as const;
}

function Labelled({ label, className, htmlFor, children }: { label?: ReactNode; className?: string; htmlFor: string; children: ReactNode }) {
  if (label === undefined) return <>{children}</>;
  return (
    <div className={`field-group ${className ?? ""}`}>
      <label htmlFor={htmlFor}>{label}</label>
      {children}
    </div>
  );
}

export const DictationInput = forwardRef<HTMLInputElement, InputProps>(function DictationInput(props, ref) {
  const [dp, rest] = split(props);
  const el = useRef<HTMLInputElement>(null);
  useImperativeHandle(ref, () => el.current as HTMLInputElement);
  const ui = useDictationUI(el, dp);
  const onChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => dp.onValueChange(e.target.value), [dp]);
  const autoId = useId();
  const id = rest.id ?? autoId;
  return (
    <Labelled label={dp.label} className={dp.wrapperClassName} htmlFor={id}>
      <div className={`stt-field ${dp.compact ? "stt-field--compact" : ""}`}>
        <input dir="auto" {...rest} id={id} ref={el} value={dp.value} onChange={onChange} />
        <Controls ui={ui} props={dp} multiline={false} />
      </div>
    </Labelled>
  );
});

export const DictationTextarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function DictationTextarea(props, ref) {
  const [dp, rest] = split(props);
  const el = useRef<HTMLTextAreaElement>(null);
  useImperativeHandle(ref, () => el.current as HTMLTextAreaElement);
  const ui = useDictationUI(el, dp);
  const onChange = useCallback((e: React.ChangeEvent<HTMLTextAreaElement>) => dp.onValueChange(e.target.value), [dp]);
  const autoId = useId();
  const id = rest.id ?? autoId;
  return (
    <Labelled label={dp.label} className={dp.wrapperClassName} htmlFor={id}>
      <div className="stt-field stt-field--multiline">
        <textarea dir="auto" rows={4} {...rest} id={id} ref={el} value={dp.value} onChange={onChange} />
        <Controls ui={ui} props={dp} multiline />
      </div>
    </Labelled>
  );
});
