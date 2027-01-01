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
function targetCoverage(t,c){
 if(!exact(t,"regions,state,targets_sha256")||!pin(t.targets_sha256)||!Array.isArray(t.regions)||t.regions.length>128||
 !["not-bound","partial","available"].includes(t.state))invalid();
 if(t.state==="not-bound"){
  if(t.regions.length)invalid();
  return;
 }
 if(t.state!==(c.truncated||c.categories.other>0?"partial":"available")||!t.regions.length)invalid();
 const seen=new Set(),observed=new Map(c.regions.map(r=>[r.region,r]));
 let total=0;
 for(const r of t.regions){
  if(!exact(r,"region,targets")||!id(r.region)||seen.has(r.region)||!Array.isArray(r.targets)||!r.targets.length||r.targets.length>32)invalid();
  seen.add(r.region);total+=r.targets.length;
  const row=observed.get(r.region),ids=new Set(),reviewed=new Set(),provisional=new Set();
  for(const x of r.targets){
   if(!exact(x,"count_basis,id,kind,observed_clips,shortfall_clips,target_clips")||!id(x.id)||ids.has(x.id)||
   !["phrase","phones","word-phones","word-phones-exact","pitch-rise","pitch-fall"].includes(x.kind)||
   !count(x.target_clips)||x.target_clips<1||x.target_clips>100||!count(x.observed_clips)||x.observed_clips>(row?.clips??0))invalid();
   ids.add(x.id);
   const phrase=x.kind==="phrase";
   const hits=phrase?row?.reviewed_phrase_hits:row?.provisional_acoustic_hits;
   (phrase?reviewed:provisional).add(x.id);
   if(x.count_basis!==(phrase?"reviewed-transcript":"provisional-acoustic")||
    x.observed_clips!==(Object.hasOwn(hits??{},x.id)?hits[x.id]:0)||
    x.shortfall_clips!==(t.state==="available"?Math.max(0,x.target_clips-x.observed_clips):null))invalid();
  }
  if(Object.keys(row?.reviewed_phrase_hits??{}).some(k=>!reviewed.has(k))||
   Object.keys(row?.provisional_acoustic_hits??{}).some(k=>!provisional.has(k)))invalid();
 }
 if(total>128||c.regions.some(r=>!seen.has(r.region)))invalid();
}

const edges={
 speech_quality:[.7,.8,.9],clean_background:[.7,.8,.9],overlap:[.01,.025,.05],
 music:[.01,.025,.05],clipped:[.0001,.0005,.001],bandwidth_hz:[8000,12000,16000]
};
function speechMetrics(rows,c){
 if(!Array.isArray(rows)||rows.length!==c.regions.length)invalid();
 const regions=new Map(c.regions.map(r=>[r.region,r]));
 for(const m of rows){
  const r=regions.get(m?.region);
  if(!r||!exact(m,"clips,distinct_symbols,omitted_symbols,omitted_tokens,phone_boundaries_verified,phone_states,phone_tokens,quality_clips,quality_histograms,quality_seconds,region,schema,symbols,training_authorized,words,words_with_phones")||
   m.schema!=="gobshite.reviewed-speech-metrics.v1"||m.phone_boundaries_verified!==false||m.training_authorized!==false||
   m.clips!==r.clips||!exact(m.phone_states,"not-indexed,reviewed-sequences,transcript-changed,unavailable")||
   !Object.values(m.phone_states).every(count)||sum(Object.values(m.phone_states))!==r.clips||
   ![m.words,m.words_with_phones,m.phone_tokens,m.distinct_symbols,m.omitted_symbols,m.omitted_tokens,m.quality_clips].every(count)||
   m.words>1000*m.phone_states["reviewed-sequences"]||m.words_with_phones>m.words||m.phone_tokens<m.words_with_phones||
   m.phone_tokens>16000*m.phone_states["reviewed-sequences"]||m.distinct_symbols>m.phone_tokens||
   m.quality_clips>r.clips-m.phone_states["not-indexed"]||!finite(m.quality_seconds)||m.quality_seconds>r.seconds+1e-7||
   (m.quality_clips===0)!==(m.quality_seconds===0)||!Array.isArray(m.symbols)||m.symbols.length!==Math.min(128,m.distinct_symbols)||
   m.omitted_symbols!==m.distinct_symbols-m.symbols.length||m.omitted_tokens<m.omitted_symbols||
   (m.omitted_symbols===0)!==(m.omitted_tokens===0))invalid();
  const seen=new Set();
  for(const s of m.symbols){
   if(!exact(s,"clips,symbol,tokens")||typeof s.symbol!=="string"||Array.from(s.symbol).length<1||Array.from(s.symbol).length>64||
    /[\p{C}\s]/u.test(s.symbol)||seen.has(s.symbol)||!count(s.tokens)||!count(s.clips)||s.clips<1||
    s.clips>m.phone_states["reviewed-sequences"]||s.tokens<s.clips)invalid();
   seen.add(s.symbol);
  }
  if(sum(m.symbols.map(s=>s.tokens))+m.omitted_tokens!==m.phone_tokens||
   !exact(m.quality_histograms,Object.keys(edges).sort().join(",")))invalid();
  for(const [key,bounds] of Object.entries(edges)){
   const h=m.quality_histograms[key];
   if(!exact(h,"edges,seconds")||JSON.stringify(h.edges)!==JSON.stringify(bounds)||
    !Array.isArray(h.seconds)||h.seconds.length!==4||!h.seconds.every(finite)||!close(sum(h.seconds),m.quality_seconds))invalid();
  }
  regions.delete(m.region);
 }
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
 if((!exact(c,"acoustic_matches_verified,as_of_utc,categories,indexed_approved,live_export_checks_performed,policy_sha256,qualification_sha256,regions,scanned_indexed,truncated,unindexed_approved,unscanned_indexed")&&
 !exact(c,"acoustic_matches_verified,as_of_utc,categories,indexed_approved,live_export_checks_performed,policy_sha256,qualification_sha256,regions,scanned_indexed,target_coverage,truncated,unindexed_approved,unscanned_indexed")&&
 !exact(c,"acoustic_matches_verified,as_of_utc,categories,indexed_approved,live_export_checks_performed,policy_sha256,qualification_sha256,regions,reviewed_speech_metrics,scanned_indexed,target_coverage,truncated,unindexed_approved,unscanned_indexed"))||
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
 if(Object.hasOwn(c,'target_coverage'))targetCoverage(c.target_coverage,c);
 if(Object.hasOwn(c,'reviewed_speech_metrics'))speechMetrics(c.reviewed_speech_metrics,c);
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
