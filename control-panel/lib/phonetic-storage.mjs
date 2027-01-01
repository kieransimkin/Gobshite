const pin = v => typeof v === "string" && v.length === 64 && /^[0-9a-f]{64}$/.test(v);
const exact = (v,keys) => !!v && typeof v === "object" && !Array.isArray(v) && Object.keys(v).sort().join(",")===keys;
export const MAX_PHONES = 1000;
export const MAX_PER_WORD = 64;
export function validSymbol(v) {
  return typeof v==="string" && v.length>0 && v.length<=64 &&
    !/[\s\u0085\u001c-\u001f\u0000-\u001f\u007f-\u009f\uD800-\uDFFF]/u.test(v);
}
export function validRows(rows,confirmed,words) {
  if (!Array.isArray(words) || !words.length || !Array.isArray(rows) || rows.length>words.length ||
      typeof confirmed!=="boolean" || (confirmed && rows.length!==words.length)) return false;
  let previous=-1,total=0;
  for(const row of rows) {
    if (!exact(row,"phones,status,word_index") || !Number.isSafeInteger(row.word_index) ||
        row.word_index<=previous || row.word_index>=words.length ||
        !["annotated","uncertain"].includes(row.status) || !Array.isArray(row.phones) ||
        row.phones.length>MAX_PER_WORD || Boolean(row.phones.length)!==(row.status==="annotated")) return false;
    previous=row.word_index; total+=row.phones.length;
    if(total>MAX_PHONES) return false;
    let cursor=Number(words[row.word_index].start);
    const end=Number(words[row.word_index].end);
    if(!Number.isSafeInteger(cursor)||!Number.isSafeInteger(end)||cursor<0||cursor>=end) return false;
    for(const p of row.phones) {
      if(!exact(p,"end,phone,start")||!validSymbol(p.phone)||!Number.isSafeInteger(p.start)||
          !Number.isSafeInteger(p.end)||p.start<cursor||p.end<=p.start||p.end>end) return false;
      cursor=p.end;
    }
  }
  return true;
}
export function replaceWord(rows,index,phones,uncertain=false) {
  const next=rows.filter(r=>r.word_index!==index);
  if(uncertain||phones.length) next.push({word_index:index,status:uncertain?"uncertain":"annotated",phones:uncertain?[]:phones});
  return next.sort((a,b)=>a.word_index-b.word_index);
}
export function samePhones(rows,confirmed,saved) {
  const old=saved?.record?.rows??[];
  return confirmed===(saved?.record?.human_confirmation_declared??false) && rows.length===old.length &&
    rows.every((r,i)=>r.word_index===old[i].word_index && r.status===old[i].status &&
      r.phones.length===old[i].phones.length && r.phones.every((p,j)=>["phone","start","end"].every(k=>p[k]===old[i].phones[j][k])));
}
/** @param {{rows:unknown[],confirmed:boolean,previousRevision:number}|null} [submitted] */
export function readPhoneticResponse(value,binding,transcript,submitted=null) {
  if(!exact(value,"draft")) throw Error("Invalid phonetic response");
  const draft=value.draft;
  if(draft===null&&submitted===null) return null;
  if(!exact(draft,"draft_sha256,record")||!pin(draft.draft_sha256)) throw Error("Invalid phonetic receipt");
  const r=draft.record,b=r?.binding;
  if(!exact(r,"binding,human_confirmation_declared,revision,rows,schema,training_authorized,transcript_sha256")||
      r.schema!=="gobshite.youtube-phonetic-draft.v1"||r.training_authorized!==false||
      !pin(r.transcript_sha256)||r.transcript_sha256!==transcript.draft_sha256||
      transcript.record.human_confirmation_declared!==true||!Number.isSafeInteger(r.revision)||r.revision<1||
      !exact(b,"frames,item_id,observation_sha256,prepared_sha256,source_start")||
      !exact(binding,"frames,item_id,observation_sha256,prepared_sha256,source_start")||
      !Object.keys(binding).every(k=>b[k]===binding[k])||
      !validRows(r.rows,r.human_confirmation_declared,transcript.record.rows)||
      (submitted!==null&&(!samePhones(submitted.rows,submitted.confirmed,draft)||r.revision<=submitted.previousRevision)))
    throw Error("Phonetic receipt does not match requested transcript and evidence");
  return draft;
}
function windowValid(w,frames) {
  return exact(w,"end,start,status,word_index")&&Number.isSafeInteger(w.word_index)&&w.word_index>=0&&w.word_index<300&&
    Number.isSafeInteger(w.start)&&Number.isSafeInteger(w.end)&&w.start>=0&&w.start<w.end&&w.end<=frames&&
    ["compared","unknown"].includes(w.status);
}
export function readHypotheses(value,frames) {
  if(!exact(value,"status,training_authorized,words")||value.training_authorized!==false||
      !["hypotheses","unavailable"].includes(value.status)||!Array.isArray(value.words)||value.words.length>300||
      (value.status==="unavailable"&&value.words.length)) throw Error("Invalid hypothesis list");
  let cursor=0;
  for(const [i,w] of value.words.entries()) {
    if(!windowValid(w,frames)||w.word_index!==i||w.start<cursor) throw Error("Invalid hypothesis window");
    cursor=w.end;
  }
  return value;
}
export function readVariants(value,word,frames) {
  if(!exact(value,"status,training_authorized,variants,word")||value.status!=="hypotheses"||
      value.training_authorized!==false||!windowValid(value.word,frames)||
      !Object.keys(word).every(k=>value.word[k]===word[k])||
      !Array.isArray(value.variants)||value.variants.length>12) throw Error("Invalid pronunciation alternatives");
  for(const v of value.variants) {
    if(!exact(v,"intervals,phones,status")||!["compared","unsupported","insufficient-frames"].includes(v.status)||
        !Array.isArray(v.phones)||!v.phones.length||v.phones.length>1500||
        !v.phones.every(p=>typeof p==="string"&&p.length>0&&[...p].length<=64)||
        !Array.isArray(v.intervals)||v.intervals.length!==(v.status==="compared"?v.phones.length:0))
      throw Error("Invalid pronunciation variant");
    let cursor=word.start;
    for(const [i,p] of v.intervals.entries()) {
      if(!exact(p,"end,phone,start")||p.phone!==v.phones[i]||!Number.isSafeInteger(p.start)||
          !Number.isSafeInteger(p.end)||p.start<cursor||p.end<=p.start||p.end>word.end) throw Error("Invalid hypothesis phone");
      cursor=p.end;
    }
  }
  return value;
}
