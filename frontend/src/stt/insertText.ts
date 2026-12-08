/** Pure helpers for putting a transcript into a field's existing text. */

export interface Insertion {
  value: string;
  start: number; // where the transcript (without added spacing) begins in `value`
  end: number;
}

const NO_SPACE_BEFORE = /^[\s.,;:!?،؛؟)\]}»”'"]/;
const CJK = /[぀-ヿ㐀-鿿가-힯]/;

/**
 * Insert `text` into `current`, replacing the selection [selStart, selEnd).
 * Adds a separating space only where one is needed, so dictating into the middle
 * of a sentence or appending to existing notes reads naturally.
 */
export function insertTranscript(
  current: string,
  text: string,
  selStart = current.length,
  selEnd = selStart,
): Insertion {
  const t = text.trim();
  if (!t) return { value: current, start: selStart, end: selStart };
  const before = current.slice(0, selStart);
  const after = current.slice(selEnd);

  let lead = "";
  if (before && !/\s$/.test(before)) {
    const cjkJoin = CJK.test(before.slice(-1)) && CJK.test(t[0]);
    if (!cjkJoin) lead = " ";
  }
  const trail = after && !/^\s/.test(after) && !NO_SPACE_BEFORE.test(after) ? " " : "";
  const value = before + lead + t + trail + after;
  const start = before.length + lead.length;
  return { value, start, end: start + t.length };
}

/** Remove a previous insertion if the user has not edited it; otherwise return null. */
export function removeInsertion(current: string, ins: Insertion, text: string): string | null {
  if (current.slice(ins.start, ins.end) !== text.trim()) return null;
  let before = current.slice(0, ins.start);
  let after = current.slice(ins.end);
  // Drop the separator we added.
  if (/^ /.test(after) && (!before || /\s$/.test(before))) after = after.slice(1);
  else if (/ $/.test(before) && (!after || /^[\s.,;:!?]/.test(after))) before = before.slice(0, -1);
  return before + after;
}

export function countWords(text: string): number {
  const t = text.trim();
  if (!t) return 0;
  if (CJK.test(t)) return t.replace(/\s/g, "").length;
  return t.split(/\s+/).length;
}
