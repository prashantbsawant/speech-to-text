import { useEffect, useRef } from "react";

/** Scrolling level meter drawn from the live microphone signal. */
export function Waveform({ getAnalyser, active }: { getAnalyser: () => AnalyserNode | undefined; active: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const levels = useRef<number[]>([]);

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const ctx = el.getContext("2d");
    if (!ctx) return;
    let raf = 0;
    let buf: Uint8Array<ArrayBuffer> | null = null;
    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (el.width !== w * dpr || el.height !== h * dpr) {
        el.width = w * dpr;
        el.height = h * dpr;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const analyser = getAnalyser();
      let level = 0;
      if (analyser && active) {
        if (!buf || buf.length !== analyser.fftSize) buf = new Uint8Array(analyser.fftSize);
        analyser.getByteTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) {
          const v = (buf[i] - 128) / 128;
          sum += v * v;
        }
        level = Math.min(1, Math.sqrt(sum / buf.length) * 4);
      }
      const bar = 3;
      const gap = 2;
      const count = Math.floor(w / (bar + gap));
      levels.current.push(level);
      if (levels.current.length > count) levels.current.splice(0, levels.current.length - count);
      ctx.clearRect(0, 0, w, h);
      const color = getComputedStyle(el).color;
      ctx.fillStyle = color;
      const offset = count - levels.current.length;
      levels.current.forEach((l, i) => {
        const bh = Math.max(2, l * (h - 2));
        ctx.globalAlpha = active ? 0.35 + 0.65 * (i / count) : 0.3;
        ctx.fillRect((offset + i) * (bar + gap), (h - bh) / 2, bar, bh);
      });
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [getAnalyser, active]);

  return <canvas ref={canvas} className="stt-wave" aria-hidden="true" />;
}
