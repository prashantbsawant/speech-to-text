/**
 * End-to-end check of dictation in the real UI, in Chromium with a fake microphone.
 *
 * Expects the backend running at E2E_BASE_URL (default http://127.0.0.1:8765) serving
 * the built frontend. For CI, run it with STT_ENGINE=fake APP_ENV=test so that no GPU
 * is needed; against a real Cohere Transcribe deployment, set E2E_AUDIO to a WAV of
 * real speech and E2E_EXPECT to a phrase it contains.
 *
 *   E2E_AUDIO=path/to/speech.wav node e2e/dictation.e2e.mjs
 */
import assert from "node:assert/strict";
import { createRequire } from "node:module";

// Use the project's playwright if installed, else a globally installed one (NODE_PATH).
const { chromium } = createRequire(import.meta.url)("playwright");

const BASE = process.env.E2E_BASE_URL ?? "http://127.0.0.1:8765";
const AUDIO = process.env.E2E_AUDIO;
const EXPECT = process.env.E2E_EXPECT ?? "segment";
const SHOTS = process.env.E2E_SCREENSHOTS;
if (!AUDIO) throw new Error("Set E2E_AUDIO to a WAV file used as the fake microphone input.");

const browser = await chromium.launch({
  args: [
    "--use-fake-ui-for-media-stream", // auto-accept the permission prompt
    "--use-fake-device-for-media-stream",
    `--use-file-for-fake-audio-capture=${AUDIO}`,
  ],
});
const results = [];
const step = async (name, fn) => {
  try {
    await fn();
    results.push(`PASS ${name}`);
  } catch (e) {
    results.push(`FAIL ${name}: ${e.message.split("\n")[0]}`);
    process.exitCode = 1;
  }
};

async function newPage(viewport = { width: 1280, height: 860 }) {
  const ctx = await browser.newContext({ viewport, permissions: ["microphone"] });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => results.push(`PAGE ERROR ${e.message}`));
  return page;
}

async function dictate(page, field, { seconds = 2.5, pause = false } = {}) {
  const wrap = page.locator(".stt-field", { has: field });
  await wrap.locator(".stt-mic").click();
  await wrap.locator(".stt-panel--recording").waitFor();
  if (pause) {
    await page.waitForTimeout(800);
    await wrap.getByRole("button", { name: "Pause recording" }).click();
    await wrap.locator(".stt-panel--paused").waitFor();
    const t1 = await wrap.locator(".stt-timer").textContent();
    await page.waitForTimeout(1200);
    assert.equal(await wrap.locator(".stt-timer").textContent(), t1, "timer must not advance while paused");
    await wrap.getByRole("button", { name: "Resume recording" }).click();
    await wrap.locator(".stt-panel--recording").waitFor();
  }
  await page.waitForTimeout(seconds * 1000);
  await wrap.locator(".stt-mic").click(); // the mic became a stop control
  await wrap.locator(".stt-panel--done, .stt-panel--error").waitFor({ timeout: 60_000 });
  return wrap;
}

await step("task title + description dictation persists through the existing save", async () => {
  const page = await newPage();
  await page.goto(`${BASE}/tasks`);
  const title = page.getByLabel("Title");
  const prefix = `Follow up ${Date.now()}:`;
  await title.fill(prefix);
  const wrap = await dictate(page, title, { pause: true });
  assert.ok(await wrap.locator(".stt-panel--done").isVisible(), await wrap.locator(".stt-panel").textContent());
  const value = await title.inputValue();
  assert.ok(value.startsWith(prefix + " ") && new RegExp(EXPECT, "i").test(value), value);
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/done.png` });
  const desc = page.getByLabel("Description");
  await dictate(page, desc);
  await desc.press("End");
  await desc.type(" (edited by hand)");
  await page.getByRole("button", { name: "Add task" }).click();
  await page.getByText(value).waitFor();
  const tasks = await (await page.request.get(`${BASE}/api/tasks`)).json();
  assert.equal(tasks[0].title, value);
  assert.match(tasks[0].description, /\(edited by hand\)$/);
});

await step("recording UI shows timer, waveform and stop control", async () => {
  const page = await newPage();
  await page.goto(`${BASE}/meetings`);
  const notes = page.getByLabel(/Meeting notes/);
  const wrap = page.locator(".stt-field", { has: notes });
  await wrap.locator(".stt-mic").click();
  await wrap.locator(".stt-panel--recording").waitFor();
  await page.waitForTimeout(1600);
  assert.match(await wrap.locator(".stt-timer").textContent(), /^0:0[1-2]$/);
  assert.equal(await wrap.locator(".stt-mic").getAttribute("aria-label"), "Stop recording and transcribe");
  assert.ok(await wrap.locator("canvas.stt-wave").isVisible());
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/recording.png` });
  await wrap.getByRole("button", { name: "Cancel recording" }).click();
  await wrap.locator(".stt-panel").waitFor({ state: "detached" });
  assert.equal(await notes.inputValue(), "", "cancel inserts nothing");
});

await step("undo and re-record replace the dictated text", async () => {
  const page = await newPage();
  await page.goto(`${BASE}/messages`);
  const body = page.getByLabel("Message", { exact: true });
  await body.fill("Hello team,");
  let wrap = await dictate(page, body);
  const first = await body.inputValue();
  assert.notEqual(first, "Hello team,");
  await wrap.getByRole("button", { name: "Undo" }).click();
  assert.equal(await body.inputValue(), "Hello team,");
  wrap = await dictate(page, body);
  await wrap.getByRole("button", { name: "Re-record" }).click();
  await wrap.locator(".stt-panel--recording").waitFor();
  await page.waitForTimeout(1500);
  await wrap.locator(".stt-mic").click();
  await wrap.locator(".stt-panel--done").waitFor({ timeout: 60_000 });
  const v = await body.inputValue();
  assert.ok(v.startsWith("Hello team, ") && v.split(EXPECT).length === 2, `re-record replaced, not appended: ${v}`);
  await wrap.getByRole("button", { name: "Delete recording" }).click();
  assert.equal(await body.inputValue(), v, "deleting the recording keeps the text");
});

await step("recovers from a dropped upload and a 503 while polling", async () => {
  const page = await newPage();
  let dropped = 0;
  let failedPolls = 0;
  await page.route("**/api/transcription/process", (route) => (dropped++ === 0 ? route.abort("connectionreset") : route.continue()));
  await page.route("**/api/transcription/status/**", (route) =>
    failedPolls++ < 1 ? route.fulfill({ status: 503, body: "{}", contentType: "application/json" }) : route.continue(),
  );
  await page.request.delete(`${BASE}/api/chat`, { headers: { "X-Requested-With": "fetch" } });
  await page.goto(`${BASE}/assistant`);
  const box = page.getByLabel("Message", { exact: true });
  const wrap = await dictate(page, box);
  assert.ok(await wrap.locator(".stt-panel--done").isVisible(), await wrap.locator(".stt-panel").textContent());
  assert.ok(dropped >= 2 && failedPolls >= 2);
  // Dictation only filled the box; nothing is sent until the user presses Send.
  assert.equal((await (await page.request.get(`${BASE}/api/chat`)).json()).length, 0);
  await page.getByRole("button", { name: "Send" }).click();
  await page.locator(".bubble--user").waitFor();
});

await step("server errors are shown with a working Retry", async () => {
  const page = await newPage();
  let calls = 0;
  await page.route("**/api/transcription/start", (route) =>
    calls++ < 4 ? route.fulfill({ status: 500, body: '{"detail":{"code":"x","message":"Service down","retryable":true}}', contentType: "application/json" }) : route.continue(),
  );
  await page.goto(`${BASE}/enquiries`);
  await page.getByRole("button", { name: "New enquiry" }).click();
  const subject = page.getByLabel("Subject");
  const wrap = await dictate(page, subject);
  await wrap.locator(".stt-panel--error").waitFor();
  assert.match(await wrap.locator(".stt-panel").textContent(), /Service down/);
  await wrap.getByRole("button", { name: "Retry" }).click();
  await wrap.locator(".stt-panel--done").waitFor({ timeout: 60_000 });
  assert.match(await subject.inputValue(), new RegExp(EXPECT, "i"));
});

await step("Arabic language selection and RTL fields", async () => {
  const page = await newPage();
  await page.goto(`${BASE}/enquiries`);
  await page.getByRole("button", { name: "New enquiry" }).click();
  const desc = page.getByLabel("Description");
  const wrap = page.locator(".stt-field", { has: desc });
  await wrap.locator(".stt-lang").click();
  await wrap.getByRole("dialog").getByLabel("Language").selectOption("ar");
  await wrap.getByRole("dialog").getByRole("button", { name: "Done" }).click();
  assert.equal((await wrap.locator(".stt-lang").textContent()).trim(), "AR");
  const req = page.waitForRequest("**/api/transcription/start");
  await dictate(page, desc);
  assert.equal(JSON.parse((await req).postData()).language, "ar");
  await desc.fill("مرحبا، أريد عرض سعر");
  assert.equal(await desc.evaluate((el) => getComputedStyle(el).direction), "rtl");
});

await step("works on a phone-sized screen", async () => {
  const page = await newPage({ width: 390, height: 844 });
  await page.goto(`${BASE}/tasks`);
  const wrap = await dictate(page, page.getByLabel("Title"));
  assert.ok(await wrap.locator(".stt-panel--done").isVisible());
  const box = await wrap.locator(".stt-panel").boundingBox();
  assert.ok(box.x >= 0 && box.x + box.width <= 390, "panel fits the screen");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/mobile.png` });
});

await browser.close();
console.log(results.join("\n"));
