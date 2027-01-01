import React from "react";
import {readOverview,duration,label} from "../lib/corpus-overview.mjs";

type Diversity={distinct:number;effective_count:number;largest_duration_share:number};
type Distribution=Record<string,number>;
type Region={region:string;clips:number;seconds:number;speaker_diversity:Diversity;source_diversity:Diversity;
 source_kind_seconds:Distribution;reviewed_context_seconds:Record<string,Distribution>;
 reviewed_phrase_hits:Distribution;provisional_acoustic_hits:Distribution};
type Target={id:string;kind:string;count_basis:string;target_clips:number;observed_clips:number;shortfall_clips:number|null};
type TargetCoverage={state:string;targets_sha256:string;regions:{region:string;targets:Target[]}[]};
type SpeechMetrics={region:string;clips:number;phone_states:Record<string,number>;words:number;words_with_phones:number;
 phone_tokens:number;distinct_symbols:number;symbols:{symbol:string;tokens:number;clips:number}[];omitted_symbols:number;
 omitted_tokens:number;quality_clips:number;quality_seconds:number;quality_histograms:Record<string,{edges:number[];seconds:number[]}>};
type Coverage={policy_sha256:string;qualification_sha256:string;as_of_utc:string;indexed_approved:number;unindexed_approved:number;
 scanned_indexed:number;unscanned_indexed:number;truncated:boolean;categories:{counted:number;stale:number;other:number;unassigned:number};regions:Region[];target_coverage?:TargetCoverage;reviewed_speech_metrics?:SpeechMetrics[]};
type Snapshot={decisions:{pending:number;approved:number;rejected:number};coverage_state:string;coverage:Coverage|null};
type Props={api:(payload:object,signal:AbortSignal)=>Promise<Response>};
type State={snapshot:Snapshot|null;busy:boolean;error:boolean;region:string};
const unavailable:Record<string,string>={
 "legacy-registry":"The registry predates the coverage index. The normal host workflow will initialize it.",
 "uninitialized":"No coverage policy has been bound. Run the existing host coverage workflow.",
 "stale-policy":"The cached coverage policy or regional profiles are outdated. Refresh the index on the host."
};
const pct=(v:number)=>(100*v).toFixed(1)+"%";
function Bars({values,total,format,title}:{values:Distribution;total:number;format:(v:number)=>string;title:string}){
 return <div className="coverage-bars" aria-label={title}>{Object.entries(values).map(([k,v])=><div key={k}>
  <div className="coverage-bar-label"><span>{label(k)}</span><strong>{format(v)}</strong></div>
  <progress value={v} max={total||1} aria-label={label(k)+" "+title}/>
 </div>)}</div>;
}
function HitTable({hits,title,note}:{hits:Distribution;title:string;note:string}){
 return <section className="card"><h2>{title}</h2><p className="muted">{note}</p>
  {Object.keys(hits).length?<div className="corpus-table"><table><thead><tr><th>Target ID</th><th>Clips with hit</th></tr></thead>
   <tbody>{Object.entries(hits).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])).map(([key,n])=><tr key={key}><td className="mono">{key}</td><td>{n.toLocaleString()}</td></tr>)}</tbody></table></div>:
   <p>No positive hits reported in this projection.</p>}
 </section>;
}
function TargetInventory({coverage}:{coverage:TargetCoverage|undefined}){
 const bound=coverage&&coverage.state!=="not-bound";
 const rows=bound?coverage.regions.flatMap(r=>r.targets.map(t=>({...t,region:r.region}))):[];
 const complete=coverage?.state==="available";
 return <section className="card" aria-label="Collection target coverage">
  <p className="eyebrow">BOUND COLLECTION INVENTORY</p><h2>Collection target coverage</h2>
  {!bound?<p>Target inventory not yet bound. The normal host coverage refresh will retain the matching definitions. Shortfalls are unknown.</p>:<>
   <p>{complete?"Complete cached scan for the bound qualification. Excluded stale or unassigned clips are not counted.":"Partial or mixed-qualification coverage. Observed hits are lower bounds; shortfalls are unknown."}</p>
   <div className="coverage-kpis"><div><span>Configured targets</span><strong>{rows.length}</strong></div>
    <div><span>Reviewed phrase targets</span><strong>{rows.filter(t=>t.kind==="phrase").length}</strong></div>
    <div><span>Provisional acoustic targets</span><strong>{rows.filter(t=>t.kind!=="phrase").length}</strong></div></div>
   <p className="muted">A clip can hit multiple targets. Provisional acoustic hits are not verified phonemes, and meeting a minimum is not export approval.</p>
   <div className="corpus-table"><table><thead><tr><th>Region</th><th>Target</th><th>Evidence basis</th><th>Observed / minimum</th><th>Shortfall (clips)</th></tr></thead>
    <tbody>{rows.map(t=><tr key={t.region+"/"+t.id}><td>{label(t.region)}</td><td className="mono">{t.id}<br/><small>{label(t.kind)}</small></td>
     <td>{t.count_basis==="reviewed-transcript"?"Reviewed text":"Provisional acoustic"}</td><td>{t.observed_clips} / {t.target_clips}
      <progress className="target-progress" value={Math.min(t.observed_clips,t.target_clips)} max={t.target_clips} aria-label={label(t.region)+" "+t.id+" observed hits"}/></td>
     <td>{t.shortfall_clips===null?"Unknown":t.shortfall_clips===0?"Minimum met":t.shortfall_clips}</td></tr>)}</tbody></table></div>
   <details><summary>Bound target inventory digest</summary><p className="mono corpus-digest">{coverage.targets_sha256}</p></details>
  </>}
 </section>;
}
const metricLabels:Record<string,string>={speech_quality:"Speech quality",clean_background:"Clean background",overlap:"Overlap",music:"Music",clipped:"Clipped audio",bandwidth_hz:"Bandwidth"};
function QualityBins({name,histogram,total}:{name:string;histogram:{edges:number[];seconds:number[]};total:number}){
 const fmt=(v:number)=>name==="bandwidth_hz"?(v/1000).toLocaleString()+" kHz":(v*100).toLocaleString(undefined,{maximumFractionDigits:3})+"%";
 const bounds=histogram.edges;
 return <div><h3>{metricLabels[name]}</h3><div className="coverage-bars">{histogram.seconds.map((seconds,i)=>{
  const bin=i===0?"Below "+fmt(bounds[0]):i===3?fmt(bounds[2])+" and above":fmt(bounds[i-1])+" to below "+fmt(bounds[i]);
  return <div key={i}><div className="coverage-bar-label"><span>{bin}</span><strong>{duration(seconds)}</strong></div>
   <progress value={seconds} max={total||1} aria-label={metricLabels[name]+" "+bin}/></div>;
 })}</div></div>;
}
function ReviewedSpeech({metrics,totalSeconds}:{metrics:SpeechMetrics|undefined;totalSeconds:number}){
 return <section className="card" aria-label="Reviewed speech evidence">
  <p className="eyebrow">INDEPENDENTLY REVIEWED STAGED EVIDENCE</p><h2>Reviewed phone sequences and acoustic quality</h2>
  {!metrics?<p>Reviewed speech metrics are not available in this snapshot.</p>:<>
   <p className="muted">Counts use reviewed word-level phone labels only when the staged and final transcript match exactly. They do not verify phone boundaries, pronunciation accuracy or a complete phoneme inventory.</p>
   <div className="coverage-kpis"><div><span>Phone tokens</span><strong>{metrics.phone_tokens.toLocaleString()}</strong></div>
    <div><span>Distinct phone labels</span><strong>{metrics.distinct_symbols.toLocaleString()}</strong></div>
    <div><span>Words with phone labels</span><strong>{metrics.words_with_phones.toLocaleString()} / {metrics.words.toLocaleString()}</strong></div></div>
   <Bars title="Phone evidence status" total={metrics.clips} format={n=>n.toLocaleString()} values={metrics.phone_states}/>
   {metrics.phone_states["not-indexed"]>0&&<p className="stage-warning">Older entries have not yet been enriched. The normal host coverage refresh processes them in bounded batches.</p>}
   {metrics.symbols.length?<div className="corpus-table"><table><thead><tr><th>Reviewed phone label</th><th>Occurrences</th><th>Clips with label</th></tr></thead>
    <tbody>{metrics.symbols.map(s=><tr key={s.symbol}><td>{s.symbol}</td><td>{s.tokens.toLocaleString()}</td><td>{s.clips.toLocaleString()}</td></tr>)}</tbody></table></div>:<p>No reviewed phone labels reported in this snapshot.</p>}
   {metrics.omitted_symbols>0&&<p className="muted">{metrics.omitted_symbols.toLocaleString()} further labels ({metrics.omitted_tokens.toLocaleString()} tokens) omitted from the bounded display.</p>}
   <h2>Reviewed acoustic distributions</h2>
   <p>{metrics.quality_clips} / {metrics.clips} counted clips · {duration(metrics.quality_seconds)} / {duration(totalSeconds)} covered by full-span reviewed quality intervals.</p>
   <p className="muted">Duration-weighted interval scores clipped to the native recording span; not fresh measurements, audio sample statistics or current export checks.</p>
   {metrics.quality_clips>0?<div className="coverage-context">{Object.entries(metrics.quality_histograms).map(([name,h])=>
    <QualityBins key={name} name={name} histogram={h} total={metrics.quality_seconds}/>)}</div>:<p>No fully covered reviewed acoustic intervals reported.</p>}
  </>}
 </section>;
}
export default class CorpusCoverage extends React.Component<Props,State>{
 state:State={snapshot:null,busy:false,error:false,region:""};
 private controller:AbortController|null=null;
 componentDidMount(){void this.refresh();}
 componentWillUnmount(){this.controller?.abort();}
 private async refresh(){
  if(this.controller)return;
  const controller=new AbortController();this.controller=controller;
  this.setState({snapshot:null,busy:true,error:false});
  try{
   const response=await this.props.api({operation:"corpus-overview"},controller.signal);
   const snapshot=readOverview(await response.json()) as Snapshot;
   if(!controller.signal.aborted)this.setState(s=>({snapshot,region:snapshot.coverage?.regions.some(r=>r.region===s.region)?s.region:
    [...(snapshot.coverage?.regions??[])].sort((a,b)=>b.seconds-a.seconds||a.region.localeCompare(b.region))[0]?.region??""}));
  }catch{if(!controller.signal.aborted)this.setState({error:true});}
  finally{if(this.controller===controller){this.controller=null;if(!controller.signal.aborted)this.setState({busy:false});}}
 }
 render(){
  const {snapshot,busy,error,region}=this.state,c=snapshot?.coverage;
  const rows=[...(c?.regions??[])].sort((a,b)=>b.seconds-a.seconds||a.region.localeCompare(b.region));
  const total=rows.reduce((n,r)=>n+r.seconds,0),selected=rows.find(r=>r.region===region);
  return <section className="coverage-view" aria-label="Corpus coverage dashboard">
   <section className="card"><div className="section-head"><div><p className="eyebrow">RESEARCH CORPUS / OVERVIEW</p><h2>Corpus coverage</h2></div>
    <button disabled={busy} onClick={()=>this.refresh()}>Refresh overview</button></div>
    <p>Historical review decisions and cached regional coverage. No live export checks performed; export and training are not authorized.</p>
    {busy&&<p role="status">Reading corpus overview…</p>}{error&&<p role="alert" className="stage-warning">Coverage unavailable or inconsistent. Refresh to request a new snapshot.</p>}
    {snapshot&&<div className="coverage-kpis">{(["pending","approved","rejected"] as const).map(k=><div key={k}>
      <span>{label(k)} decisions</span><strong>{snapshot.decisions[k].toLocaleString()}</strong></div>)}</div>}
   </section>
   {snapshot&&!c&&<section className="card"><h2>Coverage not available</h2><p>{unavailable[snapshot.coverage_state]}</p><p>Missing coverage is not measured zero.</p></section>}
   {c&&<>
    <section className="card"><div className="section-head"><div><p className="eyebrow">INDEX COMPLETENESS</p><h2>{c.truncated?"Partial coverage snapshot":"Index scan complete"}</h2></div><span className="mono">{c.as_of_utc}</span></div>
     <div className="coverage-kpis"><div><span>Counted clips</span><strong>{c.categories.counted.toLocaleString()}</strong></div>
      <div><span>Counted duration</span><strong>{duration(total)}</strong></div><div><span>Indexed approved</span><strong>{c.indexed_approved.toLocaleString()} / {snapshot!.decisions.approved.toLocaleString()}</strong></div></div>
     <Bars title="Approved decision accounting" total={snapshot!.decisions.approved} format={n=>n.toLocaleString()}
      values={{counted:c.categories.counted,"stale-grant-or-entry":c.categories.stale,"other-qualification":c.categories.other,
      "unassigned-region":c.categories.unassigned,"unindexed":c.unindexed_approved,"unscanned":c.unscanned_indexed}}/>
     {c.truncated&&<p className="stage-warning">Some approved clips are not represented. Do not treat this partial snapshot as collection shortfalls or a complete distribution.</p>}
     <p className="muted">Scanned {c.scanned_indexed.toLocaleString()} cached entries. Cached expiry and revocation exclusions are not live grant or PCM validation. Complete scans can still exclude clips.</p>
     <details><summary>Coverage policy and qualification digests</summary><p className="mono corpus-digest">Policy: {c.policy_sha256}</p><p className="mono corpus-digest">Qualification: {c.qualification_sha256}</p></details>
    </section>
    <TargetInventory coverage={c.target_coverage}/>
    <section className="card"><h2>Regional duration</h2>
     <p className="muted">Counted indexed clips only. Regions absent from the projection are unknown, not zero. Speaker aliases and source IDs are not necessarily unique people or independent sources across regions.</p>
     {rows.length?<><Bars title="Regional duration share" total={total} format={duration} values={Object.fromEntries(rows.map(r=>[r.region,r.seconds]))}/>
      <div className="corpus-table"><table><thead><tr><th>Region</th><th>Clips</th><th>Duration</th><th>Speaker aliases</th><th>Source IDs</th></tr></thead><tbody>
       {rows.map(r=><tr key={r.region}><td><button aria-pressed={r.region===region} onClick={()=>this.setState({region:r.region})}>{label(r.region)}</button></td>
        <td>{r.clips}</td><td>{duration(r.seconds)}</td><td>{r.speaker_diversity.distinct}</td><td>{r.source_diversity.distinct}</td></tr>)}</tbody></table></div></>:<p>No counted regional entries in this snapshot.</p>}
    </section>
    {selected&&<>
     <section className="card"><div className="section-head"><h2>Regional detail</h2><label htmlFor="coverage-region">Region</label><select id="coverage-region" value={region} onChange={e=>this.setState({region:e.target.value})}>{rows.map(r=><option value={r.region} key={r.region}>{label(r.region)}</option>)}</select></div>
      <div className="coverage-kpis">{([["Speaker aliases",selected.speaker_diversity],["Source IDs",selected.source_diversity]] as const).map(([name,d])=><div key={name}>
       <span>{name}</span><strong>{d.distinct}</strong><p>Largest duration share: {pct(d.largest_duration_share)}<br/>Effective count: {d.effective_count.toFixed(2)}</p></div>)}</div>
      <p className="muted">Effective count discounts concentration; it is not a count of verified individuals.</p>
      <h3>Source kind duration</h3><Bars title="Source kind duration" total={selected.seconds} format={duration} values={selected.source_kind_seconds}/>
     </section>
     <section className="card"><h2>Reviewed context duration</h2><div className="coverage-context">{Object.entries(selected.reviewed_context_seconds).map(([key,values])=><div key={key}><h3>{label(key)}</h3>
      <Bars title={label(key)} total={selected.seconds} format={duration} values={values}/></div>)}</div></section>
     <div className="coverage-pair"><HitTable hits={selected.reviewed_phrase_hits} title="Reviewed phrase hits" note="Positive target hits in final reviewed text."/>
      <HitTable hits={selected.provisional_acoustic_hits} title="Provisional acoustic hits" note="Positive model-derived target hits, not verified phoneme alignments or acoustic quality."/></div>
     <ReviewedSpeech metrics={c.reviewed_speech_metrics?.find(m=>m.region===selected.region)} totalSeconds={selected.seconds}/>
    </>}
   </>}
  </section>;
 }
}
