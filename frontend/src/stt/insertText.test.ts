import { describe, expect, it } from "vitest";
import { countWords, insertTranscript, removeInsertion } from "./insertText";

describe("insertTranscript", () => {
  it("fills an empty field", () => {
    expect(insertTranscript("", " Hello world. ").value).toBe("Hello world.");
  });
  it("appends with one space", () => {
    expect(insertTranscript("Call the client.", "Then send the quote.").value).toBe("Call the client. Then send the quote.");
    expect(insertTranscript("Call the client. ", "Then.").value).toBe("Call the client. Then.");
  });
  it("inserts at the cursor and replaces a selection", () => {
    expect(insertTranscript("Meet on at 3pm", "Tuesday", 8, 8).value).toBe("Meet on Tuesday at 3pm");
    expect(insertTranscript("Meet on Monday at 3pm", "Tuesday", 8, 14).value).toBe("Meet on Tuesday at 3pm");
    expect(insertTranscript("Hello.", "world", 5, 5).value).toBe("Hello world.");
  });
  it("joins CJK without spaces and keeps Arabic intact", () => {
    expect(insertTranscript("今天", "天气很好").value).toBe("今天天气很好");
    expect(insertTranscript("مرحبا", "كيف حالك؟").value).toBe("مرحبا كيف حالك؟");
  });
  it("reports the inserted range", () => {
    const r = insertTranscript("Notes:", "first item");
    expect(r.value.slice(r.start, r.end)).toBe("first item");
  });
  it("ignores empty transcripts", () => {
    expect(insertTranscript("abc", "  ").value).toBe("abc");
  });
});

describe("removeInsertion", () => {
  it("undoes appends and mid-text inserts exactly", () => {
    for (const [cur, sel] of [["Call the client.", undefined], ["Meet on at 3pm", 8], ["", undefined]] as const) {
      const ins = insertTranscript(cur, "Tuesday", sel ?? cur.length, sel ?? cur.length);
      expect(removeInsertion(ins.value, ins, "Tuesday")).toBe(cur);
    }
  });
  it("refuses when the user edited the text", () => {
    const ins = insertTranscript("A", "bee");
    expect(removeInsertion("A bea", ins, "bee")).toBeNull();
  });
});

it("counts words", () => {
  expect(countWords("one two  three")).toBe(3);
  expect(countWords("")).toBe(0);
  expect(countWords("天气很好")).toBe(4);
});
