"use client";

import React from "react";

type QualityItem = {
  package_sha256:string;interview:string;regional_lead:string;interval_index:number;
  decision:"usable-for-further-review"|"uncertain"|"reject";reference_word_error_rate:number|null;
  reference_words:number;hypothesis_words:number;quality_status:string;quality_context_count:number;
  overlap_seconds:number;clipped_fraction:number|null;event_attention_seconds:number;asr_flags:string[];
  additional_review:boolean;priority_score:number;priority_reason:string;review_sha256:string;
  training_eligible:false;training_authorized:false;priority:number;
};
type QualityQueue = {schema:"gobshite.decte-quality-queue.v1";items:QualityItem[];
  completed:number;additional_review_required:number;training_authorized:false};
type Word = {text:string;start:number;end:number;confidence?:number|null;anonymous_cluster?:string|null};
type Comparison = {kind:"match"|"substitution"|"deletion"|"insertion";human:Word|null;stemlab:Word|null};
type WaveChannel = {rms_dbfs:number;peak_dbfs:number;dc_offset:number;
  spectral_energy_99_hz:number|null;energy_fraction_above_8khz:number|null};
type WaveWindow = {start:number;end:number;focus_overlap_frames:number;clipped_frame_fraction:number;
  zero_frame_fraction:number;stereo_correlation:number|null;channels:WaveChannel[]};
type EventWindow = {start:number;end:number;focus_overlap_frames:number;scores:Record<string,number>};
type DiarizationWindow = {start:number;end:number;focus_overlap_frames:number;
  activity:"single-cluster-detected"|"overlap-detected"|"no-activity-detected";speakers:string[]};
type QualityWindow = {start:number;end:number;focus_overlap_frames:number;mos?:Record<string,number>};
type QualityDetail = {
  schema:"gobshite.decte-quality-detail.v1";package_sha256:string;interview:string;regional_lead:string;
  publisher_speaker_count:number;publisher_flags:string[];
  source:{rate:number;channels:number;publisher_start:number;publisher_end:number;clip_start:number;clip_end:number;
    clip_frames:number;pcm_sha256:string;wav_sha256:string;analysis_sha256:string;alignment_sha256:string;observation_sha256:string};
  review:{decision:string;reference_word_error_rate:number|null;reference_words:number;hypothesis_words:number;
    annotation_sha256:string;review_sha256:string;independence_basis:string};
  human_words:Word[];stemlab_words:Word[];comparison:Comparison[];
  acoustics:{waveform:WaveWindow[];events:EventWindow[];diarization:DiarizationWindow[];
    quality:null|{status:"estimated"|"insufficient-context";intervals:QualityWindow[];
      provenance:Record<string,unknown>|null;calibrated_quality_verified:false};
    asr_flags:string[];event_provenance:Record<string,unknown>|null;
    asr_provenance:Record<string,unknown>|null;diarization_provenance:Record<string,unknown>|null;
    analysis:Record<string,unknown>};
  proposal:{anonymous_cluster:string;speaker_verified:false;alignment_verified:false};
  training_handoff:{allowed:false;training_eligible:false;training_authorized:false;blockers:string[]};
};
type State = {token:string;queue:QualityQueue|null;selected:string;detail:QualityDetail|null;
  url:string;busy:boolean;notice:string};
const PIN=/^[0-9a-f]{64}$/;
const isPin=(v:unknown):v is string=>typeof v==="string"&&PIN.test(v);
const keys=(v:object)=>Object.keys(v).sort().join(",");
const finite=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v);
const integer=(v:unknown):v is number=>typeof v==="number"&&Number.isSafeInteger(v)&&v>=0;
const initial:State={token:"",queue:null,selected:"",detail:null,url:"",busy:false,notice:""};

export function readQualityQueue(q:QualityQueue):QualityQueue {
  if(!q||keys(q)!=="additional_review_required,completed,items,schema,training_authorized"||
    q.schema!=="gobshite.decte-quality-queue.v1"||q.training_authorized!==false||
    !Array.isArray(q.items)||q.items.length>256||q.completed!==q.items.length||
    !integer(q.additional_review_required))throw Error("Invalid post-listening queue");
  const seen=new Set<string>();
  q.items.forEach((item,i)=>{
    if(!item||keys(item)!=="additional_review,asr_flags,clipped_fraction,decision,event_attention_seconds,hypothesis_words,interval_index,interview,overlap_seconds,package_sha256,priority,priority_reason,priority_score,quality_context_count,quality_status,reference_word_error_rate,reference_words,regional_lead,review_sha256,training_authorized,training_eligible"||
      !isPin(item.package_sha256)||seen.has(item.package_sha256)||!isPin(item.review_sha256)||
      !["usable-for-further-review","uncertain","reject"].includes(item.decision)||
      typeof item.interview!=="string"||typeof item.regional_lead!=="string"||
      !integer(item.interval_index)||!integer(item.reference_words)||!integer(item.hypothesis_words)||
      !integer(item.quality_context_count)||!finite(item.overlap_seconds)||item.overlap_seconds<0||
      !finite(item.event_attention_seconds)||item.event_attention_seconds<0||
      (item.clipped_fraction!==null&&(!finite(item.clipped_fraction)||item.clipped_fraction<0||item.clipped_fraction>1))||
      (item.reference_word_error_rate!==null&&(!finite(item.reference_word_error_rate)||item.reference_word_error_rate<0))||
      !Array.isArray(item.asr_flags)||!item.asr_flags.every(v=>typeof v==="string")||
      typeof item.quality_status!=="string"||typeof item.additional_review!=="boolean"||
      !finite(item.priority_score)||item.priority_score<0||typeof item.priority_reason!=="string"||
      !integer(item.priority)||item.priority!==i+1||item.training_eligible!==false||
      item.training_authorized!==false||(item.additional_review!==(item.decision!=="reject")))
      throw Error("Invalid quality queue item");
    seen.add(item.package_sha256);
  });
  if(q.additional_review_required!==q.items.filter(x=>x.additional_review).length)
    throw Error("Quality queue totals differ");
  for(let i=1;i<q.items.length;i++){
    const previous=q.items[i-1],current=q.items[i];
    if(previous.additional_review<current.additional_review||
      (previous.additional_review===current.additional_review&&previous.priority_score<current.priority_score))
      throw Error("Quality queue priority ordering differs");
  }
  return q;
}

function readWord(value:Word):Word {
  if(!value||keys(value)!=="end,start,text"&&keys(value)!=="anonymous_cluster,confidence,end,start,text"&&
    keys(value)!=="confidence,end,start,text"&&keys(value)!=="anonymous_cluster,end,start,text"||
    typeof value.text!=="string"||!integer(value.start)||!integer(value.end)||value.end<=value.start||
    (value.confidence!==undefined&&value.confidence!==null&&(!finite(value.confidence)||value.confidence<0||value.confidence>1)))
    throw Error("Invalid comparison word");
  return value;
}
export function readQualityDetail(d:QualityDetail,packagePin:string):QualityDetail {
  if(!d||d.schema!=="gobshite.decte-quality-detail.v1"||d.package_sha256!==packagePin||
    !isPin(d.package_sha256)||!d.source||!d.review||!d.acoustics||
    !["usable-for-further-review","uncertain","reject"].includes(d.review.decision)||
    !isPin(d.source.wav_sha256)||!isPin(d.source.pcm_sha256)||!isPin(d.source.analysis_sha256)||
    !isPin(d.source.alignment_sha256)||!isPin(d.source.observation_sha256)||
    !integer(d.source.rate)||d.source.rate<8000||d.source.rate>96000||
    ![1,2].includes(d.source.channels)||!integer(d.source.publisher_start)||
    !integer(d.source.publisher_end)||!integer(d.source.clip_start)||!integer(d.source.clip_end)||
    d.source.clip_start<d.source.publisher_start||d.source.clip_end>d.source.publisher_end||
    d.source.clip_end<=d.source.clip_start||d.source.clip_frames!==d.source.clip_end-d.source.clip_start||
    !isPin(d.review.annotation_sha256)||!isPin(d.review.review_sha256)||
    !Array.isArray(d.human_words)||!Array.isArray(d.stemlab_words)||!Array.isArray(d.comparison)||
    d.comparison.length>1000||!d.training_handoff||d.training_handoff.allowed!==false||
    d.training_handoff.training_eligible!==false||d.training_handoff.training_authorized!==false||
    !Array.isArray(d.training_handoff.blockers)||!d.training_handoff.blockers.every(x=>typeof x==="string")||
    d.proposal?.speaker_verified!==false||d.proposal?.alignment_verified!==false||
    !Array.isArray(d.acoustics.waveform)||!Array.isArray(d.acoustics.events)||
    !Array.isArray(d.acoustics.diarization)||!Array.isArray(d.acoustics.asr_flags))
    throw Error("Invalid post-listening evidence detail");
  d.human_words.forEach(readWord);d.stemlab_words.forEach(readWord);
  for(const row of d.comparison){
    if(!row||!["match","substitution","deletion","insertion"].includes(row.kind)||
      (row.human!==null&&row.human===undefined)||(row.stemlab!==null&&row.stemlab===undefined))
      throw Error("Invalid word alignment");
    if(row.human)readWord(row.human);if(row.stemlab)readWord(row.stemlab);
  }
  if(d.acoustics.quality&&(d.acoustics.quality.calibrated_quality_verified!==false||
      !["estimated","insufficient-context"].includes(d.acoustics.quality.status)||
      !Array.isArray(d.acoustics.quality.intervals)))throw Error("Invalid perceptual quality evidence");
  return d;
}
async function sha256(bytes:BufferSource){
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),n=>n.toString(16).padStart(2,"0")).join("");
}
function scalarMetrics(value:unknown):[string,number][] {
  if(!value||typeof value!=="object"||Array.isArray(value))return [];
  return Object.entries(value as Record<string,unknown>).filter(([,v])=>finite(v)) as [string,number][];
}
const time=(frame:number,rate:number)=>(frame/rate).toFixed(2)+" s";
const percent=(value:number|null)=>value===null?"Not measured":(value*100).toFixed(2)+"%";

export default class QualityEditor extends React.Component<Record<string,never>,State>{
  state:State={...initial};
  private controller:AbortController|null=null;
  private blob="";
  componentWillUnmount(){this.controller?.abort();this.controller=null;this.clearAudio();}
  private clearAudio(){if(this.blob)URL.revokeObjectURL(this.blob);this.blob="";}
  private async post(body:object,signal:AbortSignal){
    const response=await fetch("/api/review",{method:"POST",headers:{"Content-Type":"application/json",
      Authorization:"Bearer "+this.state.token},body:JSON.stringify(body),cache:"no-store",credentials:"omit",signal});
    if(!response.ok)throw Error(response.status===401?"Access token rejected":response.status===429?
      "Reviewer busy; retry shortly":"Post-listening evidence unavailable");
    return response;
  }
  private run=async(action:(signal:AbortSignal)=>Promise<void>)=>{
    if(this.controller)return;
    const controller=new AbortController();this.controller=controller;this.setState({busy:true,notice:""});
    try{await action(controller.signal);}
    catch(error){if(!controller.signal.aborted)this.setState({notice:error instanceof Error?error.message:"Evidence unavailable"});}
    finally{if(this.controller===controller){this.controller=null;this.setState({busy:false});}}
  };
  private connect=()=>this.run(async signal=>{
    const response=await this.post({operation:"decte-quality-queue"},signal);
    const queue=readQualityQueue(await response.json());
    if(signal.aborted)return;
    this.setState({queue});
    if(queue.items.length)await this.loadItem(queue.items[0].package_sha256,signal);
  });
  private loadItem=async(packageSha:string,signal:AbortSignal)=>{
    const detailResponse=await this.post({operation:"decte-quality-detail",package_sha256:packageSha},signal);
    const detail=readQualityDetail(await detailResponse.json(),packageSha);
    const audioResponse=await this.post({operation:"decte-audio",package_sha256:packageSha},signal);
    const bytes=await audioResponse.arrayBuffer();
    if(bytes.byteLength<44||bytes.byteLength>8*1024*1024||await sha256(bytes)!==detail.source.wav_sha256)
      throw Error("Replayed audio differs from the reviewed source");
    if(signal.aborted)return;
    this.clearAudio();this.blob=URL.createObjectURL(new Blob([bytes],{type:"audio/wav"}));
    this.setState({detail,url:this.blob,selected:packageSha});
  };
  private selectItem=(packageSha:string)=>this.run(signal=>this.loadItem(packageSha,signal));
  private renderQueue(){
    const queue=this.state.queue;
    return <aside className="card queue quality-queue"><h2>Reviewed recordings</h2>
      <p className="muted">{queue?.completed??0} completed · {queue?.additional_review_required??0} need further attention</p>
      {!queue?.items.length?<p>No completed independent reviews are available yet.</p>:
        <div className="decte-queue-list">{queue.items.map(item=><button type="button" key={item.package_sha256}
          className={"decte-queue-item"+(this.state.selected===item.package_sha256?" active":"")}
          disabled={this.state.busy||this.state.selected===item.package_sha256}
          aria-current={this.state.selected===item.package_sha256?"true":undefined}
          onClick={()=>void this.selectItem(item.package_sha256)}>
          <strong>{item.interview} · interval {item.interval_index+1}</strong>
          <small>{item.regional_lead} · {item.decision.replaceAll("-"," ")}</small>
          <small>{item.priority_reason}</small>
          <small>Priority {item.priority} · WER {item.reference_word_error_rate===null?"—":(item.reference_word_error_rate*100).toFixed(1)+"%"}</small>
          <small>Quality {item.quality_status} · overlap {item.overlap_seconds.toFixed(1)} s · clipped {percent(item.clipped_fraction)}</small>
        </button>)}</div>}
      <p className="muted">Machine evidence is revealed only after a completed independent listening review.</p>
    </aside>;
  }
  private renderComparison(d:QualityDetail){
    const rate=d.source.rate;
    return <section className="card quality-card"><div className="section-head"><div><h2>Human annotation vs StemLab hypothesis</h2>
      <p className="muted">Deterministic word-level edit alignment; timestamps remain on the original recording clock.</p></div>
      <span className="mode">WER {d.review.reference_word_error_rate===null?"—":(d.review.reference_word_error_rate*100).toFixed(1)+"%"}</span></div>
      <div className="quality-alignment-head"><span>Human reference</span><span>StemLab hypothesis</span><span>Difference</span></div>
      <div className="quality-alignment">{d.comparison.map((row,i)=><div className={"quality-alignment-row "+row.kind} key={i}>
        <div>{row.human?<><strong>{row.human.text}</strong><small>{time(row.human.start,rate)}–{time(row.human.end,rate)}</small></>:<em>—</em>}</div>
        <div>{row.stemlab?<><strong>{row.stemlab.text}</strong><small>{time(row.stemlab.start,rate)}–{time(row.stemlab.end,rate)}
          {finite(row.stemlab.confidence)?" · "+(row.stemlab.confidence*100).toFixed(0)+"% model confidence":""}</small></>:<em>—</em>}</div>
        <span className="quality-edit-kind">{row.kind}</span>
      </div>)}</div>
      <p className="muted">{d.review.reference_words} human words · {d.review.hypothesis_words} hypothesis words.
        ASR confidence is a model score, not a probability of correctness.</p>
    </section>;
  }
  private renderAcoustics(d:QualityDetail){
    const a=d.acoustics,rate=d.source.rate;
    return <div className="quality-evidence-grid">
      <section className="card quality-card"><h2>Native acoustic measurements</h2>
        <p className="muted">Measured on native-rate channels in 500 ms windows. Spectral energy is diagnostic, not a bandwidth or quality verdict.</p>
        {!a.waveform.length?<p>No native waveform measurements were retained.</p>:<div className="quality-window-list">
          {a.waveform.map((w,i)=><div className="quality-window" key={i}>
            <div className="section-head"><strong>{time(w.start,rate)}–{time(w.end,rate)}</strong>
              <small>Clipped {percent(w.clipped_frame_fraction)} · zero {percent(w.zero_frame_fraction)}</small>{w.stereo_correlation===null?"":<small> · stereo correlation {w.stereo_correlation.toFixed(3)}</small>}</div>
            {w.channels.map((c,j)=><div className="quality-channel" key={j}>
              <span>Channel {j+1}</span><strong>{c.rms_dbfs.toFixed(1)} dBFS RMS</strong>
              <small>Peak {c.peak_dbfs.toFixed(1)} dBFS · DC {c.dc_offset.toFixed(4)}
                {c.spectral_energy_99_hz===null?"":" · 99% spectral energy "+c.spectral_energy_99_hz.toFixed(0)+" Hz"}
                {c.energy_fraction_above_8khz===null?"":" · >8 kHz energy "+percent(c.energy_fraction_above_8khz)}</small>
              <div className="quality-meter"><span style={{width:Math.max(0,Math.min(100,(c.rms_dbfs+72)/72*100))+"%"}}/></div>
            </div>)}
          </div>)}</div>}
      </section>
      <section className="card quality-card"><h2>Speech, music and singing evidence</h2>
        <p className="muted">Raw StemLab event scores; caution intervals are prompts for review, not automatic rejection.</p>
        {!a.events.length?<p>No event intervals were retained.</p>:a.events.map((e,i)=><div className="quality-window" key={i}>
          <strong>{time(e.start,rate)}–{time(e.end,rate)}</strong>
          {Object.entries(e.scores).map(([label,value])=><div className="quality-score" key={label}>
            <span>{label}</span><strong>{(value*100).toFixed(1)}%</strong><div className="quality-meter"><span style={{width:(value*100)+"%"}}/></div>
          </div>)}</div>)}
      </section>
      <section className="card quality-card"><h2>Speaker activity and overlap</h2>
        <p className="muted">Anonymous diarization clusters are local to this analysis block. They do not identify persistent people.</p>
        {!a.diarization.length?<p>No speaker activity intervals were retained.</p>:a.diarization.map((row,i)=><div className={"quality-window "+(row.activity==="overlap-detected"?"overlap-window":"")} key={i}>
          <div className="section-head"><strong>{time(row.start,rate)}–{time(row.end,rate)}</strong>
            <span className="quality-edit-kind">{row.activity.replaceAll("-"," ")}</span></div>
          <small>{row.speakers.length?row.speakers.join(", "):"No anonymous cluster detected"}</small>
          <small>{row.focus_overlap_frames===0?"Publisher-interval context outside the selected clip":row.focus_overlap_frames+" native frames overlap the selected clip"}</small>
        </div>)}
      </section>
      <section className="card quality-card"><h2>Perceptual quality estimate</h2>
        <p className="muted">StemLab P.835-style estimates are uncalibrated research observations, not verified MOS or a training gate.</p>
        {!a.quality?<p>Not analysed. No perceptual quality model was configured for this run.</p>:
          <><p><strong>{a.quality.status.replaceAll("-"," ")}</strong> · {a.quality.intervals.length} context intervals</p>
            {a.quality.intervals.map((row,i)=><div className="quality-window" key={i}>
              <strong>{time(row.start,rate)}–{time(row.end,rate)}</strong>
              <div className="quality-mos">{scalarMetrics(row.mos).map(([name,value])=><span key={name}>
                <small>{name}</small><strong>{value.toFixed(2)}</strong></span>)}</div>
            </div>)}
            <p className="muted">Model provenance: {a.quality.provenance?JSON.stringify(a.quality.provenance):"not supplied"}</p>
          </>}
      </section>
    </div>;
  }
  render(){
    const s=this.state,d=s.detail;
    return <main className="shell decte-review quality-review"><header className="topbar">
      <div className="brand"><span className="brand-mark">G</span><div><strong>GOBSHITE</strong><small>Post-listening evidence workspace</small></div></div>
      <nav className="quality-nav"><a href="/decte">Independent listening</a><a href="/">Recording review</a></nav></header>
      <div className="heading"><div><p className="eyebrow">DECTE / POST-LISTENING</p><h1>Quality and evidence</h1>
        <p>Inspect human/ASR differences, native audio measurements, event scores, speaker activity and perceptual estimates.</p></div>
        <span className="mode">No training authorization</span></div>
      {!s.queue?<section className="card login"><h2>Unlock post-listening workspace</h2>
        <form onSubmit={e=>{e.preventDefault();void this.connect();}}>
          <label htmlFor="quality-token">Local access token</label>
          <input id="quality-token" type="password" autoComplete="off" minLength={32} maxLength={256}
            required value={s.token} disabled={s.busy} onChange={e=>this.setState({token:e.target.value})}/>
          <button className="primary" disabled={s.busy||s.token.length<32}>{s.busy?"Verifying completed reviews…":"Load quality queue"}</button>
        </form></section>:
        <div className="workspace quality-workspace">{this.renderQueue()}
          <section className="inspector">{!d?<section className="card placeholder"><h2>{(s.queue?.items.length??0)?"Select a reviewed recording":"No completed reviews yet"}</h2>
              <p>{(s.queue?.items.length??0)?"The selected evidence could not be loaded. Choose a recording from the queue to retry.":"Complete an independent listening review before revealing StemLab hypotheses and acoustic evidence."}</p>
              <a href="/decte">Open independent listening</a></section>:
            <>
              <section className="card quality-card"><div className="section-head"><div><p className="eyebrow">{d.interview} · {d.regional_lead}</p>
                <h2>Interval {d.source.publisher_start}–{d.source.publisher_end} frames</h2>
                <p className="muted">Clip {time(d.source.clip_start,d.source.rate)}–{time(d.source.clip_end,d.source.rate)} ·
                  {d.source.rate} Hz · {d.source.channels===1?"mono":"stereo"} · {d.publisher_speaker_count} publisher-reported speakers</p></div>
                <span className="mode">{d.review.decision.replaceAll("-"," ")}</span></div>
                <audio controls preload="metadata" src={s.url}/>
                <div className="quality-metrics">
                  <div><small>Word error rate</small><strong>{d.review.reference_word_error_rate===null?"—":(d.review.reference_word_error_rate*100).toFixed(1)+"%"}</strong></div>
                  <div><small>Human words</small><strong>{d.review.reference_words}</strong></div>
                  <div><small>StemLab words</small><strong>{d.review.hypothesis_words}</strong></div>
                  <div><small>Anonymous cluster</small><strong>{d.proposal.anonymous_cluster}</strong></div>
                </div>
                <p className="muted">The regional lead is publisher provenance, not confirmation of the speaker's accent. The source interval speaker count is not a persistent identity.</p>
              </section>
              {this.renderComparison(d)}
              {this.renderAcoustics(d)}
              <section className="card quality-card"><h2>Evidence provenance</h2>
                <div className="quality-hashes">{Object.entries(d.source).filter(([k])=>k.endsWith("sha256")).map(([k,v])=>
                  <div key={k}><span>{k.replaceAll("_"," ")}</span><code>{String(v)}</code></div>)}</div>
                <p className="muted">ASR flags: {d.acoustics.asr_flags.length?d.acoustics.asr_flags.join(", "):"none recorded"}.
                  Publisher flags: {d.publisher_flags.length?d.publisher_flags.join(", "):"none recorded"}.</p>
                <details><summary>Provider provenance</summary><pre>{JSON.stringify({
                  analysis:d.acoustics.analysis,events:d.acoustics.event_provenance,asr:d.acoustics.asr_provenance,
                  diarization:d.acoustics.diarization_provenance,
                  quality:d.acoustics.quality?.provenance??null
                },null,2)}</pre></details>
              </section>
              <section className="card quality-handoff"><h2>Training handoff</h2>
                <strong>Blocked — research evidence only</strong>
                <p>Nothing from this workspace is exported to TuneMoves or admitted to a training corpus.</p>
                <ul>{d.training_handoff.blockers.map((reason,i)=><li key={i}>{reason}</li>)}</ul>
                <p className="muted">Human/ASR agreement, acoustic scores and a positive listening decision do not establish rights, verified alignment, speaker identity or training eligibility.</p>
              </section>
            </>}
          </section>
        </div>}
      {s.notice&&<p className="notice" role="alert">{s.notice}</p>}
      <footer>Private local research · machine evidence is revealed only after independent listening · no corpus admission or training export.</footer>
    </main>;
  }
}
