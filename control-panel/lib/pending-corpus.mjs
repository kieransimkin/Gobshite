import {nativeWave} from "./native-trim.mjs";
const schema="gobshite.panel-pending-corpus.v1";
const exact=(v,keys)=>!!v&&typeof v==="object"&&!Array.isArray(v)&&Object.keys(v).sort().join(",")===keys;
const pin=v=>typeof v==="string"&&/^[0-9a-f]{64}$/.test(v)&&v.length===64;
const int=(v,min,max=Number.MAX_SAFE_INTEGER)=>Number.isSafeInteger(v)&&v>=min&&v<=max;
const string=(v,max)=>typeof v==="string"&&v.length>0&&v.length<=max;
const prob=v=>typeof v==="number"&&Number.isFinite(v)&&v>=0&&v<=1;
const interval=(a,b)=>int(a,0)&&int(b,a+1);
/** @param {string|null} [after] */
export function readCorpusPage(value,after=null) {
  if(!exact(value,"clip_ids,next_after,schema,training_authorized")||value.schema!==schema||
    value.training_authorized!==false||!Array.isArray(value.clip_ids)||value.clip_ids.length>12||
    !value.clip_ids.every((id,i)=>pin(id)&&id>(i?value.clip_ids[i-1]:after??""))||
    (value.next_after!==null&&(value.clip_ids.length!==12||value.next_after!==value.clip_ids.at(-1))))
    throw Error("Invalid pending corpus page");
  return value;
}
export function readCorpusDetail(v,key) {
  if(!exact(v,"audio,clip_id,context_inventory,decision,export_authorized,final_review_required,origin,pipeline_sha256,qualification_sha256,quality_intervals,schema,training_authorized,transcript,words")||
    v.schema!==schema||!pin(key)||v.clip_id!==key||v.decision!=="pending"||
    v.export_authorized!==false||v.training_authorized!==false||v.final_review_required!==true||
    ![v.pipeline_sha256,v.qualification_sha256].every(pin)||!string(v.transcript,120000))
    throw Error("Invalid pending clip identity");
  const a=v.audio;
  if(!exact(a,"channels,frames,pcm_sha256,sample_rate,source_frames")||!int(a.sample_rate,8000,192000)||
    ![1,2].includes(a.channels)||!int(a.frames,1,Math.floor((8*1024**2-44)/(a.channels*2)))||
    !pin(a.pcm_sha256)||!Array.isArray(a.source_frames)||a.source_frames.length!==2||
    !interval(...a.source_frames)||a.source_frames[1]-a.source_frames[0]!==a.frames)
    throw Error("Invalid native clip clock");
  const [start,end]=a.source_frames;
  let cursor=start;
  if(!Array.isArray(v.words)||v.words.length>1000||!v.words.every(w=>{
    if(!exact(w,"confidence,end,phones,start,text")||!interval(w.start,w.end)||w.start<cursor||w.end>end||
      !string(w.text,120000)||!prob(w.confidence)||!Array.isArray(w.phones)||w.phones.length>1000||
      !w.phones.every(p=>string(p,1024)))return false;
    cursor=w.end;return true;
  }))throw Error("Invalid reviewed word evidence");
  if(!Array.isArray(v.quality_intervals)||v.quality_intervals.length>20000||!v.quality_intervals.every(r=>
    exact(r,"aligned,bandwidth_hz,clean_background,clipped,end,music,overlap,speech_quality,start")&&
    interval(r.start,r.end)&&r.start<end&&start<r.end&&typeof r.aligned==="boolean"&&
    int(r.bandwidth_hz,0,Math.floor(a.sample_rate/2))&&
    [r.speech_quality,r.clean_background,r.overlap,r.music,r.clipped].every(prob)))
    throw Error("Invalid quality evidence");
  const o=v.origin;
  if(!exact(o,"capture_receipt_sha256,publisher,received_utc,source_id,source_kind")||
    !pin(o.capture_receipt_sha256)||!string(o.publisher,2000)||!string(o.source_id,128)||
    !["radio","podcast","interview","field-recording","licensed-corpus","other"].includes(o.source_kind)||
    !string(o.received_utc,64)||!Number.isFinite(Date.parse(o.received_utc)))
    throw Error("Invalid capture origin");
  if(!Array.isArray(v.context_inventory)||v.context_inventory.length>256||!v.context_inventory.every(r=>
    exact(r,"field,interval,status")&&string(r.field,128)&&
    ["publisher-reported","operator-reported","human-reviewed","model-hypothesis","unknown"].includes(r.status)&&
    (r.interval===null||(Array.isArray(r.interval)&&r.interval.length===2&&interval(...r.interval)&&r.interval[0]>=start&&r.interval[1]<=end))))
    throw Error("Invalid context inventory");
  return v;
}
export function relativeSeconds(frame,audio) {
  if(!int(frame,audio.source_frames[0],audio.source_frames[1]))throw Error("Frame outside clip");
  return (frame-audio.source_frames[0])/audio.sample_rate;
}
export async function verifyCorpusWave(bytes,audio) {
  nativeWave(bytes,audio.sample_rate,audio.channels,audio.frames);
  const digest=await crypto.subtle.digest("SHA-256",bytes.slice(44));
  const actual=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,"0")).join("");
  if(actual!==audio.pcm_sha256)throw Error("Native audio digest differs from inspected clip");
  return bytes;
}
