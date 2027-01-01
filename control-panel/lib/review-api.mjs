import { createHash, timingSafeEqual } from "node:crypto";
import { spawn } from "node:child_process";
import { isAbsolute } from "node:path";

const PIN = /^[0-9a-f]{64}$/;
const MAX_OUTPUT = 12 * 1024 * 1024;
const MAX_WAV = 8 * 1024 * 1024;
const MAX_BODY = 4096;
const MAX_DRAFT_BODY = 256 * 1024;
const DISMISS_REASONS = new Set(["not-useful", "speaker-uncertain", "quality", "rights", "duplicate", "other"]);
let busy = false;
const DECTE_OPERATIONS = new Set(["decte-queue","decte-quality-queue","decte-quality-detail","decte-task","decte-detail","decte-audio","decte-submit","decte-draft-load","decte-draft-save"]);
const IVIE_OPERATIONS = new Set(["ivie-packet","ivie-detail","ivie-audio","ivie-submit"]);
const LICENSED_OPERATIONS = new Set(["licensed-review-catalogue","licensed-review-list","licensed-review-audio","licensed-review-save"]);

function hash(value) { return createHash("sha256").update(value).digest(); }

export function authorize(request, env = process.env) {
  const origin = env.GOBSHITE_PANEL_ORIGIN || "http://127.0.0.1:3000";
  let expected;
  try { expected = new URL(origin); } catch { return 503; }
  const token = env.GOBSHITE_PANEL_TOKEN;
  if (!token || token.length < 32 || token.length > 256 ||
      !/^[A-Za-z0-9_-]+$/.test(token) ||
      expected.origin !== origin ||
      !["127.0.0.1", "[::1]", "localhost"].includes(expected.hostname)) return 503;
  if (request.headers.get("host") !== expected.host ||
      request.headers.get("origin") !== origin ||
      request.headers.get("sec-fetch-site") === "cross-site") return 403;
  const supplied = request.headers.get("authorization") || "";
  if (supplied.length > 263 || !timingSafeEqual(hash(supplied), hash("Bearer " + token))) return 401;
  return 200;
}

export function validateRequest(data) {
  if (!data || typeof data !== "object" || Array.isArray(data)) throw Error("Invalid request");
  const keys = Object.keys(data).sort().join(",");
  if (DECTE_OPERATIONS.has(data.operation)) {
    const pinned = v => typeof v === "string" && v.length === 64 && PIN.test(v);
    if (["decte-queue","decte-quality-queue","decte-task"].includes(data.operation) && keys === "operation") return data;
    if (["decte-task","decte-detail","decte-quality-detail","decte-audio","decte-draft-load"].includes(data.operation) && keys === "operation,package_sha256" && pinned(data.package_sha256)) return data;
    if (data.operation === "decte-draft-save" && keys === "draft,expected_sha256,operation,package_sha256" &&
        pinned(data.package_sha256) && (data.expected_sha256 === null || pinned(data.expected_sha256))) {
      const d = data.draft;
      if (d && typeof d === "object" && !Array.isArray(d) &&
          Object.keys(d).sort().join(",") === "decision,evidence,package_sha256,pending,schema,words" &&
          d.schema === "gobshite.decte-panel-draft.v1" && d.package_sha256 === data.package_sha256 &&
          ["","usable-for-further-review","reject","uncertain"].includes(d.decision) &&
          typeof d.evidence === "string" && d.evidence.length <= 64 && typeof d.pending === "boolean" &&
          Array.isArray(d.words) && d.words.length <= 500 &&
          d.words.every(w => w && typeof w === "object" && !Array.isArray(w) &&
            Object.keys(w).sort().join(",") === "end,start,text" && typeof w.text === "string" &&
            w.text.length <= 100 && !/[\u0000-\u001f\u007f-\u009f\uD800-\uDFFF]/u.test(w.text) &&
            [w.start,w.end].every(v => typeof v === "string" && v.length <= 15 && !/[^0-9]/.test(v))) &&
          Buffer.byteLength(JSON.stringify(data)) <= MAX_DRAFT_BODY) return data;
    }
    if (data.operation === "decte-submit" && keys === "annotation,operation,package_sha256" && pinned(data.package_sha256)) {
      const a = data.annotation;
      if (a && typeof a === "object" && !Array.isArray(a) &&
          Object.keys(a).sort().join(",") === "decision,independent_of_asr,listening_evidence_sha256,package_sha256,schema,words" &&
          a.schema === "gobshite.decte-independent-review.v1" && a.package_sha256 === data.package_sha256 &&
          pinned(a.listening_evidence_sha256) && a.independent_of_asr === true &&
          ["usable-for-further-review","reject","uncertain"].includes(a.decision) &&
          Array.isArray(a.words) && a.words.length <= 500 && (a.decision !== "usable-for-further-review" || a.words.length > 0) &&
          a.words.every(w => w && typeof w === "object" && !Array.isArray(w) && Object.keys(w).sort().join(",") === "end,start,text" &&
            Number.isSafeInteger(w.start) && Number.isSafeInteger(w.end) && w.start >= 0 && w.end > w.start &&
            typeof w.text === "string" && w.text.trim().length > 0 && w.text.length <= 100) &&
          Buffer.byteLength(JSON.stringify(data)) <= MAX_DRAFT_BODY) return data;
    }
    throw Error("Invalid DECTE request");
  }
  if (data.operation === "licensed-review-catalogue" && keys === "operation") return data;
  if (LICENSED_OPERATIONS.has(data.operation) && ("model_sha256" in data || "page" in data)) {
    const {model_sha256,page,...rest}=data;
    if (data.operation === "licensed-review-catalogue" || typeof model_sha256 !== "string" ||
        model_sha256.length !== 64 || !PIN.test(model_sha256) || !Number.isInteger(page) || page < 0 || page >= 32)
      throw Error("Invalid historical review selection");
    validateRequest(rest);
    return data;
  }
  if (keys === "operation" && ["corpus-overview","ivie-packet","licensed-review-list"].includes(data.operation)) return data;
  const licensedPins = () => [data.history_sha256,data.task_id,data.pcm_sha256].every(v => typeof v === "string" && v.length === 64 && PIN.test(v));
  if (data.operation === "licensed-review-audio" && keys === "history_sha256,operation,pcm_sha256,task_id" && licensedPins()) return data;
  if (data.operation === "licensed-review-save" && keys === "confirmed,decision,history_sha256,operation,pcm_sha256,task_id" &&
      licensedPins() && data.confirmed === true && ["useful","not-useful"].includes(data.decision)) return data;
  if (keys === "operation,packet_sha256,task_id" && ["ivie-detail","ivie-audio"].includes(data.operation) &&
      [data.packet_sha256,data.task_id].every(v => typeof v === "string" && v.length === 64 && PIN.test(v))) return data;
  if (keys === "operation,packet_sha256,submission" && data.operation === "ivie-submit" &&
      typeof data.packet_sha256 === "string" && data.packet_sha256.length === 64 && PIN.test(data.packet_sha256) &&
      data.submission && typeof data.submission === "object" && !Array.isArray(data.submission) &&
      data.submission.packet_sha256 === data.packet_sha256 &&
      Buffer.byteLength(JSON.stringify(data)) <= MAX_DRAFT_BODY) return data;
  if (keys === "after,operation" && data.operation === "list" &&
      (data.after === null || (typeof data.after === "string" && PIN.test(data.after)))) return data;
  if (keys === "item,operation,prepared_pin" && ["detail", "audio"].includes(data.operation) &&
      typeof data.item === "string" && PIN.test(data.item) &&
      typeof data.prepared_pin === "string" && PIN.test(data.prepared_pin)) return data;
  if (keys === "item,observation_pin,operation,prepared_pin,reason" && data.operation === "dismiss" &&
      [data.item, data.prepared_pin, data.observation_pin].every(pin => typeof pin === "string" && PIN.test(pin)) &&
      DISMISS_REASONS.has(data.reason)) return data;
  if (keys === "item,observation_pin,operation,prepared_pin" && ["draft-load", "acoustic-load"].includes(data.operation) &&
      [data.item, data.prepared_pin, data.observation_pin].every(pin => typeof pin === "string" && PIN.test(pin))) return data;
  if (keys === "confirmed,expected_sha256,item,observation_pin,operation,prepared_pin,rows" && data.operation === "draft-save" &&
      [data.item, data.prepared_pin, data.observation_pin].every(pin => typeof pin === "string" && PIN.test(pin)) &&
      (data.expected_sha256 === null || (typeof data.expected_sha256 === "string" && PIN.test(data.expected_sha256))) &&
      typeof data.confirmed === "boolean" && Array.isArray(data.rows) && data.rows.length >= 1 && data.rows.length <= 300 &&
      data.rows.every(row => row && typeof row === "object" && !Array.isArray(row) &&
        Object.keys(row).sort().join(",") === "end,start,text" && typeof row.text === "string" &&
        row.text.length <= 120 && !/[\u0000-\u001f\u007f-\u009f]/u.test(row.text) &&
        [row.start,row.end].every(v => typeof v === "string" && v.length <= 12 && !/[^0-9]/.test(v))) &&
      Buffer.byteLength(JSON.stringify(data)) <= MAX_DRAFT_BODY) return data;
  if (keys === "confirmed,expected_sha256,intervals,item,observation_pin,operation,prepared_pin" && data.operation === "acoustic-save" &&
      [data.item, data.prepared_pin, data.observation_pin].every(pin => typeof pin === "string" && pin.length === 64 && PIN.test(pin)) &&
      (data.expected_sha256 === null || (typeof data.expected_sha256 === "string" && data.expected_sha256.length === 64 && PIN.test(data.expected_sha256))) &&
      typeof data.confirmed === "boolean" && validAcousticIntervals(data.intervals, data.confirmed) &&
      Buffer.byteLength(JSON.stringify(data)) <= MAX_BODY) return data;
  const pins = values => values.every(pin => typeof pin === "string" && pin.length === 64 && PIN.test(pin));
  if (keys === "after,operation" && data.operation === "corpus-list" &&
      (data.after === null || pins([data.after]))) return data;
  if (keys === "clip_id,operation" && ["corpus-detail","corpus-audio","corpus-review-status"].includes(data.operation) &&
      pins([data.clip_id])) return data;
  if (keys === "checks,clip_id,decision,dialect,evidence,operation,speaker,transcript" &&
      data.operation === "corpus-review" && pins([data.clip_id]) &&
      ["approved","rejected"].includes(data.decision) &&
      typeof data.speaker === "string" && data.speaker.length>=1 && data.speaker.length<=128 && !/[^A-Za-z0-9_.:-]/.test(data.speaker) &&
      typeof data.dialect === "string" && data.dialect.trim().length>=1 && data.dialect.length<=100 && !data.dialect.includes("\0") &&
      typeof data.transcript === "string" && data.transcript.trim().length>=1 && data.transcript.length<=16000 &&
      typeof data.evidence === "string" && data.evidence.trim().length>=20 && data.evidence.length<=2000 &&
      data.checks && typeof data.checks === "object" && !Array.isArray(data.checks) &&
      Object.keys(data.checks).sort().join(",")==="audio_quality,context,privacy,speaker_attribution,split_independence,synthesis_rights,transcript,whole_clip" &&
      Object.values(data.checks).every(v=>typeof v==="boolean") &&
      (data.decision==="rejected"||Object.values(data.checks).every(Boolean))) return data;
  if (keys === "item,observation_pin,operation,prepared_pin" && data.operation === "stage-status" &&
      pins([data.item,data.prepared_pin,data.observation_pin])) return data;
  if (keys === "decision_pin,item,observation_pin,operation,prepared_pin" && data.operation === "stage-submit" &&
      pins([data.decision_pin,data.item,data.prepared_pin,data.observation_pin])) return data;
  if (keys === "item,observation_pin,operation,prepared_pin" && data.operation === "review-readiness" &&
      pins([data.item,data.prepared_pin,data.observation_pin])) return data;
  if (keys === "item,observation_pin,operation,prepared_pin,word_index" && data.operation === "phone-hypotheses" &&
      pins([data.item,data.prepared_pin,data.observation_pin]) &&
      (data.word_index === null || (Number.isSafeInteger(data.word_index) && data.word_index >= 0 && data.word_index < 300))) return data;
  if (keys === "item,observation_pin,operation,prepared_pin,transcript_pin" && data.operation === "phonetic-load" &&
      pins([data.item,data.prepared_pin,data.observation_pin,data.transcript_pin])) return data;
  if (keys === "confirmed,expected_sha256,item,observation_pin,operation,prepared_pin,rows,transcript_pin" && data.operation === "phonetic-save" &&
      pins([data.item,data.prepared_pin,data.observation_pin,data.transcript_pin]) &&
      (data.expected_sha256 === null || pins([data.expected_sha256])) &&
      typeof data.confirmed === "boolean" && validPhoneRows(data.rows) &&
      Buffer.byteLength(JSON.stringify(data)) <= MAX_DRAFT_BODY) return data;
  throw Error("Invalid request");
}

function validPhoneRows(rows) {
  if (!Array.isArray(rows) || rows.length > 300) return false;
  let previous = -1, total = 0;
  return rows.every(row => {
    if (!row || typeof row !== "object" || Array.isArray(row) ||
        Object.keys(row).sort().join(",") !== "phones,status,word_index" ||
        !Number.isSafeInteger(row.word_index) || row.word_index <= previous || row.word_index >= 300 ||
        !["annotated","uncertain"].includes(row.status) || !Array.isArray(row.phones) ||
        row.phones.length > 64 || Boolean(row.phones.length) !== (row.status === "annotated")) return false;
    previous = row.word_index;
    total += row.phones.length;
    if (total > 1000) return false;
    let cursor = 0;
    return row.phones.every(p => {
      if (!p || typeof p !== "object" || Array.isArray(p) || Object.keys(p).sort().join(",") !== "end,phone,start" ||
          typeof p.phone !== "string" || !p.phone || p.phone.length > 64 ||
          /[\s\u0000-\u001f\u007f-\u009f\uD800-\uDFFF]/u.test(p.phone) ||
          !Number.isSafeInteger(p.start) || !Number.isSafeInteger(p.end) || p.start < cursor || p.end <= p.start) return false;
      cursor = p.end;
      return true;
    });
  });
}

function validAcousticIntervals(intervals, confirmed) {
  if (!Array.isArray(intervals) || intervals.length > 12 || (confirmed && !intervals.length)) return false;
  const options = {background:["clean","noise-present","uncertain"],overlap:["absent","present","uncertain"],
    music:["absent","present","uncertain"],clipping:["not-audible","audible","uncertain"],clarity:["clear","impaired","uncertain"]};
  let previous = 0;
  return intervals.every(row => {
    if (!row || typeof row !== "object" || Array.isArray(row) ||
        Object.keys(row).sort().join(",") !== "background,clarity,clipping,end,music,overlap,start" ||
        !Number.isSafeInteger(row.start) || !Number.isSafeInteger(row.end) ||
        row.start < previous || row.end <= row.start) return false;
    previous = row.end;
    return Object.entries(options).every(([field, allowed]) => (!confirmed && row[field] === null) || allowed.includes(row[field]));
  });
}

export async function readRequest(request) {
  if (request.headers.get("content-type") !== "application/json" || !request.body) throw Error("Invalid body");
  const reader = request.body.getReader();
  let size = 0;
  const chunks = [];
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_DRAFT_BODY) { await reader.cancel(); throw Error("Body too large"); }
      chunks.push(Buffer.from(value));
    }
    const data = validateRequest(JSON.parse(Buffer.concat(chunks).toString("utf8")));
    if (size > MAX_BODY && !["draft-save","phonetic-save","corpus-review","ivie-submit","decte-submit","decte-draft-save"].includes(data.operation)) throw Error("Body too large");
    return data;
  } finally { reader.releaseLock(); }
}

export function invoke(data, signal, env = process.env) {
  validateRequest(data);
  if (busy) return Promise.reject(Object.assign(Error("Busy"), { status: 429 }));
  const python = env.GOBSHITE_PANEL_PYTHON;
  const ivie = IVIE_OPERATIONS.has(data.operation);
  const decte = DECTE_OPERATIONS.has(data.operation);
  const licensed = LICENSED_OPERATIONS.has(data.operation);
  const explicitHistory = Boolean(env.GOBSHITE_PANEL_LIBRIVOX_HISTORY || env.GOBSHITE_PANEL_LIBRIVOX_HISTORY_SHA256);
  const single = env.GOBSHITE_LICENSED_SPEECH_SCHEDULE || "";
  const queue = env.GOBSHITE_LICENSED_SPEECH_QUEUE || "";
  const licensedConfigured = isAbsolute(env.GOBSHITE_LIBRIVOX_REVIEW_STORE || "") &&
    (explicitHistory ?
      (isAbsolute(env.GOBSHITE_PANEL_LIBRIVOX_HISTORY || "") &&
       PIN.test(env.GOBSHITE_PANEL_LIBRIVOX_HISTORY_SHA256 || "")) :
      (isAbsolute(env.GOBSHITE_PANEL_STATE || "") &&
       !(single && queue) && (!(single || queue) || isAbsolute(single || queue)) &&
       (!env.GOBSHITE_PANEL_LIBRIVOX_MODEL_SHA256 || PIN.test(env.GOBSHITE_PANEL_LIBRIVOX_MODEL_SHA256)) &&
       /^(?:[0-9]|[12][0-9]|3[01])$/.test(env.GOBSHITE_PANEL_LIBRIVOX_HISTORY_PAGE || "0")));
  if (!python || !isAbsolute(python) || (decte ?
      (!isAbsolute(env.GOBSHITE_PANEL_DECTE_TASK || "") || !PIN.test(env.GOBSHITE_PANEL_DECTE_TASK_SHA256 || "")) : licensed ?
      !licensedConfigured : ivie ?
      (!isAbsolute(env.GOBSHITE_PANEL_IVIE_ROOT || "") || !/^timing-packet-[0-9a-f]{64}\.json$/.test(env.GOBSHITE_PANEL_IVIE_PACKET || "")) :
      (!isAbsolute(env.GOBSHITE_PANEL_STATE || "") || !isAbsolute(env.GOBSHITE_PANEL_INVENTORY || ""))))
    return Promise.reject(Object.assign(Error("Not configured"), { status: 503 }));
  if (signal?.aborted) return Promise.reject(Error("Aborted"));
  busy = true;
  return new Promise((resolve, reject) => {
    let child;
    try {
      const childEnv = { ...env };
      delete childEnv.GOBSHITE_PANEL_TOKEN;
      child = spawn(python, ["-m", decte ? "gobshite.panel_decte" : licensed ? "gobshite.panel_licensed_review" : ivie ? "gobshite.panel_ivie" : "gobshite.youtube_panel"], {
        env: childEnv, shell: false, windowsHide: true, stdio: ["pipe", "pipe", "ignore"]
      });
    } catch (err) { busy = false; reject(err); return; }
    const chunks = [];
    let size = 0, failed = false;
    const cancel = () => { failed = true; child.kill("SIGKILL"); };
    const timeout = setTimeout(cancel, 120000);
    signal?.addEventListener("abort", cancel, { once: true });
    child.stdout.on("data", chunk => {
      size += chunk.length;
      if (size > MAX_OUTPUT) cancel();
      else if (!failed) chunks.push(chunk);
    });
    child.stdin.on("error", () => { failed = true; });
    child.on("error", () => { failed = true; });
    child.on("close", code => {
      busy = false;
      clearTimeout(timeout);
      signal?.removeEventListener("abort", cancel);
      if (failed || code !== 0) {
        reject(Object.assign(Error("Review unavailable"), { status: code === 3 ? 403 : 503 })); return;
      }
      try { resolve(JSON.parse(Buffer.concat(chunks).toString("utf8"))); }
      catch { reject(Error("Invalid bridge output")); }
    });
    child.stdin.end(JSON.stringify(data));
  });
}

export function responseHeaders(extra = {}) {
  return { "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", ...extra };
}

export function audioResponse(value, range) {
  if (!value || typeof value.wav_base64 !== "string" || value.wav_base64.length > Math.ceil(MAX_WAV / 3) * 4 ||
      !/^[A-Za-z0-9+/]+={0,2}$/.test(value.wav_base64)) throw Error("Invalid audio");
  const bytes = Buffer.from(value.wav_base64, "base64");
  if (bytes.length < 44 || bytes.length > MAX_WAV || bytes.toString("ascii", 0, 4) !== "RIFF" ||
      bytes.toString("ascii", 8, 12) !== "WAVE") throw Error("Invalid WAV");
  const base = { "Content-Type": "audio/wav", "Accept-Ranges": "bytes" };
  if (range === null) return new Response(bytes, { headers: responseHeaders({ ...base, "Content-Length": String(bytes.length) }) });
  const m = /^bytes=(\d{1,12})-(\d{0,12})$/.exec(range);
  const suffix = /^bytes=-(\d{1,12})$/.exec(range);
  const start = m ? Number(m[1]) : suffix && Number(suffix[1]) > 0 ? Math.max(0, bytes.length - Number(suffix[1])) : -1;
  const end = m && m[2] ? Math.min(Number(m[2]), bytes.length - 1) : bytes.length - 1;
  if (start < 0 || start >= bytes.length || end < start)
    return new Response(null, { status: 416, headers: responseHeaders({ ...base, "Content-Range": "bytes */" + bytes.length }) });
  return new Response(bytes.subarray(start, end + 1), { status: 206, headers: responseHeaders({
    ...base, "Content-Length": String(end - start + 1), "Content-Range": "bytes " + start + "-" + end + "/" + bytes.length
  }) });
}
