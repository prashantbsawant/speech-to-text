import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { SttConfig, TranscriptMode } from "./types";

/** Used until /api/transcription/config loads (and if it cannot be reached). */
const FALLBACK: SttConfig = {
  languages: [
    { code: "auto", name: "Detect automatically", native: "Auto", dir: "auto" },
    { code: "en", name: "English", native: "English", dir: "ltr" },
    { code: "ar", name: "Arabic", native: "العربية", dir: "rtl" },
    { code: "fr", name: "French", native: "Français", dir: "ltr" },
    { code: "de", name: "German", native: "Deutsch", dir: "ltr" },
    { code: "es", name: "Spanish", native: "Español", dir: "ltr" },
    { code: "it", name: "Italian", native: "Italiano", dir: "ltr" },
    { code: "pt", name: "Portuguese", native: "Português", dir: "ltr" },
    { code: "nl", name: "Dutch", native: "Nederlands", dir: "ltr" },
    { code: "pl", name: "Polish", native: "Polski", dir: "ltr" },
    { code: "el", name: "Greek", native: "Ελληνικά", dir: "ltr" },
    { code: "zh", name: "Chinese (Mandarin)", native: "中文", dir: "ltr" },
    { code: "ja", name: "Japanese", native: "日本語", dir: "ltr" },
    { code: "ko", name: "Korean", native: "한국어", dir: "ltr" },
    { code: "vi", name: "Vietnamese", native: "Tiếng Việt", dir: "ltr" },
  ],
  modes: [
    { code: "clean", name: "Clean", description: "Removes filler words and repetitions." },
    { code: "verbatim", name: "Verbatim", description: "Keeps every word as spoken." },
  ],
  max_upload_mb: 50,
  max_duration_s: 3600,
  min_duration_s: 0.3,
  model: "CohereLabs/cohere-transcribe-2.0",
};

interface Ctx {
  config: SttConfig;
  language: string;
  setLanguage: (code: string) => void;
  modeFor: (context: string, fallback: TranscriptMode) => TranscriptMode;
  setModeFor: (context: string, mode: TranscriptMode) => void;
}

const SttContext = createContext<Ctx | null>(null);

const read = (key: string) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
const write = (key: string, value: string) => {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* private mode */
  }
};

export function SpeechToTextProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<SttConfig>(FALLBACK);
  const [language, setLang] = useState(() => read("stt.language") ?? "auto");
  const [modes, setModes] = useState<Record<string, TranscriptMode>>(() => {
    try {
      return JSON.parse(read("stt.modes") ?? "{}");
    } catch {
      return {};
    }
  });

  useEffect(() => {
    fetch("/api/transcription/config", { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((c) => c && setConfig(c))
      .catch(() => {});
  }, []);

  const setLanguage = useCallback((code: string) => {
    setLang(code);
    write("stt.language", code);
  }, []);
  const modeFor = useCallback((ctx: string, fallback: TranscriptMode) => modes[ctx] ?? fallback, [modes]);
  const setModeFor = useCallback((ctx: string, mode: TranscriptMode) => {
    setModes((m) => {
      const next = { ...m, [ctx]: mode };
      write("stt.modes", JSON.stringify(next));
      return next;
    });
  }, []);

  const value = useMemo(
    () => ({ config, language, setLanguage, modeFor, setModeFor }),
    [config, language, setLanguage, modeFor, setModeFor],
  );
  return <SttContext.Provider value={value}>{children}</SttContext.Provider>;
}

export function useSttSettings(): Ctx {
  const ctx = useContext(SttContext);
  if (!ctx) throw new Error("Wrap the app in <SpeechToTextProvider>.");
  return ctx;
}
