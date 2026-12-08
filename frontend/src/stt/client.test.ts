import { afterEach, describe, expect, it, vi } from "vitest";
import { getStatus, pollUntilDone, startJob } from "./client";
import { SttError } from "./types";

const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });

afterEach(() => vi.restoreAllMocks());

describe("transcription client", () => {
  it("sends the CSRF header and request id", async () => {
    const f = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ id: "j1", status: "created" }, 201));
    await startJob("ar", "clean", "crm.note", "req-1");
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("/api/transcription/start");
    expect((init!.headers as Record<string, string>)["X-Requested-With"]).toBe("fetch");
    expect(JSON.parse(init!.body as string)).toEqual({ language: "ar", mode: "clean", context: "crm.note", client_request_id: "req-1" });
  });

  it("retries network errors and 503s, then succeeds", async () => {
    vi.useFakeTimers();
    const f = vi
      .spyOn(globalThis, "fetch")
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(json({ detail: { code: "busy", message: "busy", retryable: true } }, 503, { "Retry-After": "1" }))
      .mockResolvedValueOnce(json({ id: "j1", status: "processing" }));
    const p = getStatus("j1");
    await vi.runAllTimersAsync();
    expect((await p).status).toBe("processing");
    expect(f).toHaveBeenCalledTimes(3);
    vi.useRealTimers();
  });

  it("does not retry client errors and surfaces the server message", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ detail: { code: "not_found", message: "Transcription not found or expired." } }, 404));
    await expect(getStatus("x")).rejects.toMatchObject({ code: "not_found", message: "Transcription not found or expired." });
    expect(globalThis.fetch).toHaveBeenCalledTimes(1);
  });

  it("polls until the job finishes", async () => {
    vi.useFakeTimers();
    const seen: string[] = [];
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(json({ id: "j", status: "queued", progress: 0 }))
      .mockResolvedValueOnce(json({ id: "j", status: "processing", progress: 0.5 }))
      .mockResolvedValueOnce(json({ id: "j", status: "completed", progress: 1, transcript: "Hi" }));
    const p = pollUntilDone("j", undefined, (j) => seen.push(j.status));
    await vi.runAllTimersAsync();
    expect((await p).transcript).toBe("Hi");
    expect(seen).toEqual(["queued", "processing", "completed"]);
    vi.useRealTimers();
  });

  it("SttError carries retryability", () => {
    expect(new SttError("x", "m", true).retryable).toBe(true);
  });
});
