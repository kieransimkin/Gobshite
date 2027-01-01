const exact=(v,keys)=>!!v&&typeof v==="object"&&!Array.isArray(v)&&Object.keys(v).sort().join(",")===keys;
const count=v=>Number.isSafeInteger(v)&&v>=0;
const finite=v=>typeof v==="number"&&Number.isFinite(v)&&v>=0;
const pin=v=>typeof v==="string"&&v.length===64&&/^[0-9a-f]{64}$/.test(v);
const id=v=>typeof v==="string"&&/^[a-z0-9][a-z0-9-]{0,63}$/.test(v)&&!/[\s]/.test(v);
const sum=values=>values.reduce((a,b)=>a+b,0);
const close=(a,b)=>Math.abs(a-b)<=1e-7*Math.max(1,a,b);
const invalid=()=>{throw Error("Invalid corpus coverage snapshot");};
const kinds=["radio","podcast","interview","field-recording","licensed-corpus","other"];
const context={
 "conversation-context":["interview","discussion","monologue","narration","spontaneous-dialogue","other","unknown","conflicting"],
 "delivery":["conversational","read","formal","animated","quiet","projected","other","unknown","conflicting"],
 "recording-conditions":["studio","outdoors","indoor","telephone","remote","other","unknown","conflicting"]
};
function distribution(v,labels,total,complete=false){
 return !!v&&typeof v==="object"&&!Array.isArray(v)&&
 (!complete||Object.keys(v).length===labels.length)&&Object.entries(v).every(([k,x])=>labels.includes(k)&&finite(x)&&x<=total+1e-7)&&
 close(sum(Object.values(v)),total);
}
function diversity(v,clips){
 return exact(v,"distinct,effective_count,largest_duration_share")&&count(v.distinct)&&v.distinct>0&&v.distinct<=clips&&
 finite(v.effective_count)&&v.effective_count>=1-1e-7&&v.effective_count<=v.distinct+1e-7&&
 finite(v.largest_duration_share)&&v.largest_duration_share>=1/v.distinct-1e-7&&v.largest_duration_share<=1+1e-7;
}
function hits(v,clips){
 return !!v&&typeof v==="object"&&!Array.isArray(v)&&Object.keys(v).length<=32&&
 Object.entries(v).every(([k,x])=>id(k)&&count(x)&&x>0&&x<=clips);
}
export function readOverview(v){
 if(!exact(v,"coverage,coverage_state,decisions,export_authorized,schema,training_authorized")||
 v.schema!=="gobshite.panel-corpus-overview.v1"||v.export_authorized!==false||v.training_authorized!==false||
 !exact(v.decisions,"approved,pending,rejected")||!Object.values(v.decisions).every(count)||
 !count(sum(Object.values(v.decisions))))invalid();
 if(v.coverage_state!=="available"){
  if(!["legacy-registry","uninitialized","stale-policy"].includes(v.coverage_state)||v.coverage!==null)invalid();
  return v;
 }
 const c=v.coverage;
 if(!exact(c,"acoustic_matches_verified,as_of_utc,categories,indexed_approved,live_export_checks_performed,policy_sha256,qualification_sha256,regions,scanned_indexed,truncated,unindexed_approved,unscanned_indexed")||
 ![c.policy_sha256,c.qualification_sha256].every(pin)||c.acoustic_matches_verified!==false||c.live_export_checks_performed!==false||
 typeof c.as_of_utc!=="string"||!/(?:Z|\+00:00)$/.test(c.as_of_utc)||!Number.isFinite(Date.parse(c.as_of_utc))||
 ![c.indexed_approved,c.unindexed_approved,c.scanned_indexed,c.unscanned_indexed].every(count)||
 c.indexed_approved+c.unindexed_approved!==v.decisions.approved||c.scanned_indexed+c.unscanned_indexed!==c.indexed_approved||
 c.scanned_indexed>5000||c.truncated!==(c.unindexed_approved+c.unscanned_indexed>0)||
 !exact(c.categories,"counted,other,stale,unassigned")||!Object.values(c.categories).every(count)||
 sum(Object.values(c.categories))!==c.scanned_indexed||!Array.isArray(c.regions)||c.regions.length>128)invalid();
 const seen=new Set();
 for(const r of c.regions){
  if(!exact(r,"clips,provisional_acoustic_hits,region,reviewed_context_seconds,reviewed_phrase_hits,seconds,source_diversity,source_kind_seconds,speaker_diversity")||
  !id(r.region)||seen.has(r.region)||!count(r.clips)||r.clips===0||!finite(r.seconds)||r.seconds<=0||r.seconds>60*r.clips||
  !diversity(r.speaker_diversity,r.clips)||!diversity(r.source_diversity,r.clips)||
  !distribution(r.source_kind_seconds,kinds,r.seconds)||!exact(r.reviewed_context_seconds,"conversation-context,delivery,recording-conditions")||
  !Object.entries(context).every(([k,labels])=>distribution(r.reviewed_context_seconds[k],labels,r.seconds,true))||
  !hits(r.reviewed_phrase_hits,r.clips)||!hits(r.provisional_acoustic_hits,r.clips))invalid();
  seen.add(r.region);
 }
 if(sum(c.regions.map(r=>r.clips))!==c.categories.counted)invalid();
 return v;
}
export function duration(seconds){
 if(seconds===0)return "0 s";
 if(seconds<60)return seconds.toFixed(seconds<1?3:1)+" s";
 return (seconds/60).toFixed(1)+" min";
}
export function label(value){
 return value.split("-").map(w=>w.charAt(0).toUpperCase()+w.slice(1)).join(" ");
}
