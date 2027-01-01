export const CHECKS={
 whole_clip:"Listened to the whole clip",
 speaker_attribution:"Verified speaker attribution",
 transcript:"Verified final transcript",
 audio_quality:"Verified acoustic suitability",
 context:"Verified contextual evidence on the host",
 privacy:"Reviewed privacy and retention requirements",
 synthesis_rights:"Verified active synthesis rights and consent",
 split_independence:"Verified source/speaker split independence"
};
const schema="gobshite.panel-corpus-decision.v1";
const exact=(v,keys)=>!!v&&typeof v==="object"&&!Array.isArray(v)&&Object.keys(v).sort().join(",")===keys;
const pin=v=>typeof v==="string"&&v.length===64&&/^[0-9a-f]{64}$/.test(v);
const well=v=>typeof v==="string"&&!/[\uD800-\uDFFF]/u.test(v);
const bounded=(v,n)=>well(v)&&v.length<=n&&v.trim().length>0&&!v.includes("\0");
export function emptyReview(transcript=""){
 return {speaker:"",dialect:"",transcript,evidence:"",checks:Object.fromEntries(Object.keys(CHECKS).map(k=>[k,false]))};
}
export function validReview(v,decision){
 return exact(v,"checks,dialect,evidence,speaker,transcript")&&["approved","rejected"].includes(decision)&&
 typeof v.speaker==="string"&&/^[A-Za-z0-9_.:-]{1,128}$/.test(v.speaker)&&!/[\s]/.test(v.speaker)&&
 bounded(v.dialect,100)&&bounded(v.transcript,16000)&&/[\p{L}\p{N}]/u.test(v.transcript)&&
 bounded(v.evidence,2000)&&v.evidence.trim().length>=20&&
 exact(v.checks,Object.keys(CHECKS).sort().join(","))&&Object.values(v.checks).every(x=>typeof x==="boolean")&&
 (decision==="rejected"||Object.values(v.checks).every(Boolean));
}
function sorted(v){
 if(Array.isArray(v))return v.map(sorted);
 if(v&&typeof v==="object")return Object.fromEntries(Object.keys(v).sort().map(k=>[k,sorted(v[k])]));
 return v;
}
async function hash(v){
 const b=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(v));
 return Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,"0")).join("");
}
export async function reviewReference(key,decision,v){
 if(!pin(key)||!validReview(v,decision))throw Error("Invalid final review");
 const review={decision,speaker:v.speaker,dialect:v.dialect,transcript:v.transcript,checks:v.checks,context:[],
   evidence_sha256:await hash(v.evidence),corrected_text_has_verified_alignment:false};
 return {clip_id:key,decision,request_sha256:await hash(JSON.stringify(sorted({clip_id:key,review})))};
}
export function readReference(v){
 if(!exact(v,"clip_id,decision,request_sha256")||!pin(v.clip_id)||!pin(v.request_sha256)||!["approved","rejected"].includes(v.decision))
  throw Error("Invalid recovery reference");
 return v;
}
/** @param {{clip_id:string,decision:string,request_sha256:string}|null} [reference] */
export function readReceipt(v,key,reference=null){
 if(!exact(v,"clip_id,decision,export_authorized,request_sha256,review_sha256,reviewed_utc,schema,training_authorized")||
 v.schema!==schema||!pin(key)||v.clip_id!==key||!["approved","rejected"].includes(v.decision)||
 !pin(v.request_sha256)||!pin(v.review_sha256)||v.export_authorized!==false||v.training_authorized!==false||
 typeof v.reviewed_utc!=="string"||!/(?:Z|[+-]\d{2}:\d{2})$/.test(v.reviewed_utc)||!Number.isFinite(Date.parse(v.reviewed_utc)))
  throw Error("Invalid final review receipt");
 if(reference&&(reference.clip_id!==key||reference.decision!==v.decision||reference.request_sha256!==v.request_sha256))
  throw Error("Final decision does not match the original request");
 return v;
}
export function readStatus(v,key){
 if(!exact(v,"clip_id,decision,export_authorized,receipt,schema,training_authorized")||v.schema!==schema||!pin(key)||v.clip_id!==key||
 v.export_authorized!==false||v.training_authorized!==false||!["pending","approved","rejected"].includes(v.decision))
  throw Error("Invalid final review status");
 if(v.decision==="pending"?v.receipt!==null:readReceipt(v.receipt,key).decision!==v.decision)throw Error("Inconsistent final review status");
 return v;
}
