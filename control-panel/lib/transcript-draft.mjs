import { parseRange } from "./native-trim.mjs";

export const MAX_WORDS = 300;
export const MAX_WORD_LENGTH = 120;

// Text is copied only on explicit request. Never copy model timestamps.
export function textOnly(words) {
  const tokens = words.flatMap(w => w.text.trim().split(/\s+/u).filter(Boolean));
  if (tokens.length > MAX_WORDS || tokens.some(t => t.length > MAX_WORD_LENGTH))
    throw Error("Transcript exceeds draft limits");
  return tokens.map(text => ({ text, start: "", end: "" }));
}

export function assessRows(rows, frames, sourceStart) {
  if (!Number.isSafeInteger(frames) || frames < 1 ||
      !Number.isSafeInteger(sourceStart) || sourceStart < 0 ||
      !Number.isSafeInteger(sourceStart + frames) ||
      !Array.isArray(rows) || rows.length < 1 || rows.length > MAX_WORDS)
    return { words: null, errors: ["Invalid candidate or word count"] };
  let previousEnd = 0;
  const words = [], errors = [];
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const text = typeof row?.text === "string" ? row.text.trim() : "";
    const range = parseRange(row?.start, row?.end, frames);
    let error = "";
    if (!text || text.length > MAX_WORD_LENGTH || /\s|[\u0000-\u001f\u007f]/u.test(text))
      error = "Enter one non-empty word";
    else if (!range) error = "Enter valid native frame boundaries";
    else if (range.start < previousEnd) error = "Overlaps preceding word";
    else {
      previousEnd = range.end;
      words.push({ text, start: sourceStart + range.start, end: sourceStart + range.end });
    }
    errors.push(error);
  }
  return { words: errors.some(Boolean) ? null : words, errors };
}
