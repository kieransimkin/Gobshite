export const MAX_INTERVALS = 12;
export const OPTIONS = {
  background: ["clean", "noise-present", "uncertain"],
  overlap: ["absent", "present", "uncertain"],
  music: ["absent", "present", "uncertain"],
  clipping: ["not-audible", "audible", "uncertain"],
  clarity: ["clear", "impaired", "uncertain"]
};
const FIELDS = Object.keys(OPTIONS);
const exact = (v, keys) => !!v && typeof v === "object" && !Array.isArray(v) && Object.keys(v).sort().join(",") === keys;
const pin = v => typeof v === "string" && v.length === 64 && /^[0-9a-f]{64}$/.test(v);

export function validIntervals(rows, confirmed, frames) {
  if (!Number.isSafeInteger(frames) || frames < 1 || typeof confirmed !== "boolean" ||
      !Array.isArray(rows) || rows.length > MAX_INTERVALS || (confirmed && !rows.length)) return false;
  let previous = 0;
  return rows.every(row => {
    if (!exact(row, "background,clarity,clipping,end,music,overlap,start") ||
        !Number.isSafeInteger(row.start) || !Number.isSafeInteger(row.end) ||
        row.start < previous || row.end <= row.start || row.end > frames) return false;
    previous = row.end;
    return FIELDS.every(field => (!confirmed && row[field] === null) || OPTIONS[field].includes(row[field]));
  });
}

export function addInterval(rows, range, frames) {
  if (!range) return null;
  const row = {start:range.start,end:range.end,background:null,overlap:null,music:null,clipping:null,clarity:null};
  const next = [...rows,row].sort((a,b)=>a.start-b.start);
  return validIntervals(next,false,frames) ? next : null;
}

export function sameAcoustic(rows, confirmed, saved) {
  const old = saved?.record?.intervals ?? [];
  return confirmed === (saved?.record?.human_confirmation_declared ?? false) &&
    rows.length === old.length && rows.every((r,i)=>["start","end",...FIELDS].every(k=>r[k]===old[i][k]));
}

/** @param {{intervals:unknown[],confirmed:boolean,previousRevision:number}|null} [submitted] */
export function readAcousticResponse(value, binding, submitted = null) {
  if (!exact(value,"draft")) throw Error("Invalid acoustic response");
  const draft=value.draft;
  if (draft===null && submitted===null) return null;
  if (!exact(draft,"draft_sha256,record") || !pin(draft.draft_sha256)) throw Error("Invalid acoustic receipt");
  const r=draft.record, b=r?.binding;
  if (!exact(r,"binding,human_confirmation_declared,intervals,revision,schema,training_authorized") ||
      r.schema!=="gobshite.youtube-acoustic-draft.v1" || r.training_authorized!==false ||
      !Number.isSafeInteger(r.revision) || r.revision<1 ||
      !exact(b,"frames,item_id,observation_sha256,prepared_sha256,source_start") ||
      !exact(binding,"frames,item_id,observation_sha256,prepared_sha256,source_start") ||
      ![b.item_id,b.prepared_sha256,b.observation_sha256].every(pin) ||
      !Object.keys(binding).every(k=>b[k]===binding[k]) ||
      !Number.isSafeInteger(b.source_start) || b.source_start<0 || !Number.isSafeInteger(b.source_start+b.frames) ||
      !validIntervals(r.intervals,r.human_confirmation_declared,b.frames) ||
      (submitted!==null && (!sameAcoustic(submitted.intervals,submitted.confirmed,draft) || r.revision<=submitted.previousRevision)))
    throw Error("Acoustic receipt does not match requested evidence");
  return draft;
}
