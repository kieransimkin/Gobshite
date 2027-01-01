import { assessRows, MAX_WORDS, MAX_WORD_LENGTH } from "./transcript-draft.mjs";

const PIN = /^[0-9a-f]{64}$/;
const exactKeys = (value, keys) => value && typeof value === "object" && !Array.isArray(value) &&
  Object.keys(value).sort().join(",") === keys;
const validPin = value => typeof value === "string" && value.length === 64 && PIN.test(value);

export function draftRowsValid(rows) {
  return Array.isArray(rows) && rows.length >= 1 && rows.length <= MAX_WORDS &&
    rows.every(row => exactKeys(row, "end,start,text") && typeof row.text === "string" &&
      row.text.length <= MAX_WORD_LENGTH && !/[\u0000-\u001f\u007f-\u009f]/u.test(row.text) &&
      // Reject lone UTF-16 surrogates rather than sending malformed Unicode to Python.
      !/[\uD800-\uDFFF]/u.test(row.text) &&
      [row.start, row.end].every(value => typeof value === "string" && value.length <= 12 && !/[^0-9]/.test(value)));
}

export function sameDraft(rows, confirmed, saved) {
  const reference = saved?.record?.rows ?? [{text:"", start:"", end:""}];
  return confirmed === (saved?.record?.human_confirmation_declared ?? false) &&
    rows.length === reference.length && rows.every((row, i) =>
      row.text === reference[i].text && row.start === reference[i].start && row.end === reference[i].end);
}

/** @param {{rows:unknown[],confirmed:boolean,previousRevision:number}|null} [submitted] */
export function readDraftResponse(value, binding, submitted = null) {
  if (!exactKeys(value, "draft")) throw Error("Invalid draft response");
  const draft = value.draft;
  if (draft === null && submitted === null) return null;
  if (!exactKeys(draft, "draft_sha256,record") || !validPin(draft.draft_sha256)) throw Error("Invalid draft receipt");
  const r = draft.record, b = r?.binding;
  if (!exactKeys(r, "binding,human_confirmation_declared,revision,rows,schema,training_authorized") ||
      r.schema !== "gobshite.youtube-transcript-draft.v1" || r.training_authorized !== false ||
      !Number.isSafeInteger(r.revision) || r.revision < 1 ||
      typeof r.human_confirmation_declared !== "boolean" ||
      !exactKeys(b, "frames,item_id,observation_sha256,prepared_sha256,source_start") ||
      ![b.item_id,b.observation_sha256,b.prepared_sha256].every(validPin) ||
      !Object.keys(binding).every(key => binding[key] === b[key]) ||
      !Number.isSafeInteger(b.frames) || b.frames < 1 || !Number.isSafeInteger(b.source_start) ||
      b.source_start < 0 || !Number.isSafeInteger(b.source_start+b.frames) ||
      !draftRowsValid(r.rows) ||
      (r.human_confirmation_declared && !assessRows(r.rows,b.frames,b.source_start).words) ||
      (submitted !== null && (!sameDraft(submitted.rows,submitted.confirmed,draft) ||
        r.revision <= submitted.previousRevision)))
    throw Error("Draft receipt does not match the requested evidence");
  return draft;
}
