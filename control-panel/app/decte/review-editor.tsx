"use client";

import React from "react";

type Task = {package_sha256:string;wav_sha256:string;rate:number;channels:number;start:number;end:number;frames:number;training_authorized:false};
type Detail = Task & {waveform:[number,number][]};
type DraftWord = {text:string;start:string;end:string};
type Decision = ""|"usable-for-further-review"|"reject"|"uncertain";
type Annotation = {schema:string;package_sha256:string;listening_evidence_sha256:string;independent_of_asr:true;decision:Decision;words:{text:string;start:number;end:number}[]};
type Submission = {operation:"decte-submit";package_sha256:string;annotation:Annotation};
type Draft = {schema:"gobshite.decte-panel-draft.v1";package_sha256:string;words:DraftWord[];decision:Decision;evidence:string;pending:boolean};
type Stored = {package_sha256:string;draft_sha256:string|null;draft:Draft|null;annotation:Annotation|null;
  receipt:{package_sha256:string;annotation_sha256:string;review_sha256:string;decision:string;reference_words:number;training_authorized:boolean}|null;training_authorized:false};
type QueueItem = {package_sha256:string;interview:string;regional_lead:string;speaker_count:number;speaker_band:string;
  publisher_flags:string[];interval_index:number;proposal_index:number;duration_seconds:number;
  status:"awaiting-review"|"saved-draft"|"submission-recovery"|"reviewed";draft_sha256:string|null;
  review_sha256:string|null;coverage_gap:number;priority_reason:string;priority:number};
type CoverageGroup = {key:string;total:number;reviewed:number;fraction:number};
type QueueView = {schema:"gobshite.decte-review-queue.v1";tasks:QueueItem[];
  coverage:{regional_lead:CoverageGroup[];speaker_band:CoverageGroup[];interview:CoverageGroup[]};
  regional_lead_is_accent_confirmation:false;training_authorized:false};
type State = {token:string;queue:QueueView|null;selected:string;detail:Detail|null;url:string;current:number;words:DraftWord[];decision:Decision;
  evidence:string;confirmed:boolean;busy:boolean;dirty:boolean;pending:Submission|null;receipt:string;notice:string;draftPin:string|null};
const PIN=/^[0-9a-f]{64}$/;
const pin=(v:unknown):v is string=>typeof v==="string"&&v.length===64&&PIN.test(v);
const integer=(v:unknown):v is number=>typeof v==="number"&&Number.isSafeInteger(v)&&v>=0;
const taskKeys="channels,end,frames,package_sha256,rate,start,training_authorized,wav_sha256";
const keys=(o:object)=>Object.keys(o).sort().join(",");
export function readQueue(q:QueueView):QueueView {
  const dims=["regional_lead","speaker_band","interview"] as const;
  if(!q||keys(q)!=="coverage,regional_lead_is_accent_confirmation,schema,tasks,training_authorized"||
    q.schema!=="gobshite.decte-review-queue.v1"||q.regional_lead_is_accent_confirmation!==false||
    q.training_authorized!==false||!Array.isArray(q.tasks)||q.tasks.length<1||q.tasks.length>256||
    !q.coverage||keys(q.coverage)!=="interview,regional_lead,speaker_band")throw Error("Invalid review queue");
  const seen=new Set<string>();
  q.tasks.forEach((t,i)=>{
    if(!t||keys(t)!=="coverage_gap,draft_sha256,duration_seconds,interval_index,interview,package_sha256,priority,priority_reason,proposal_index,publisher_flags,regional_lead,review_sha256,speaker_band,speaker_count,status"||
      !pin(t.package_sha256)||seen.has(t.package_sha256)||!Number.isSafeInteger(t.priority)||t.priority!==i+1||
      !["awaiting-review","saved-draft","submission-recovery","reviewed"].includes(t.status)||
      !["none","one","multiple"].includes(t.speaker_band)||!Number.isSafeInteger(t.speaker_count)||t.speaker_count<0||
      t.speaker_band!==(t.speaker_count===0?"none":t.speaker_count===1?"one":"multiple")||
      !Number.isSafeInteger(t.interval_index)||t.interval_index<0||!Number.isSafeInteger(t.proposal_index)||t.proposal_index<0||
      !Number.isFinite(t.duration_seconds)||t.duration_seconds<=0||!Number.isFinite(t.coverage_gap)||
      typeof t.interview!=="string"||typeof t.regional_lead!=="string"||typeof t.priority_reason!=="string"||!t.priority_reason||
      !Array.isArray(t.publisher_flags)||!t.publisher_flags.every(v=>typeof v==="string")||
      (t.draft_sha256!==null&&!pin(t.draft_sha256))||(t.review_sha256!==null&&!pin(t.review_sha256))||
      (t.status==="reviewed")!==(t.review_sha256!==null)||
      (t.status==="saved-draft"&&t.draft_sha256===null))throw Error("Invalid review queue task");
    seen.add(t.package_sha256);
  });
  for(const d of dims){
    const rows=q.coverage[d];
    if(!Array.isArray(rows)||rows.length>256)throw Error("Invalid coverage summary");
    const groups=new Set<string>();
    for(const g of rows){
      if(!g||keys(g)!=="fraction,key,reviewed,total"||typeof g.key!=="string"||groups.has(g.key)||
        !Number.isSafeInteger(g.total)||g.total<1||!Number.isSafeInteger(g.reviewed)||g.reviewed<0||g.reviewed>g.total||
        !Number.isFinite(g.fraction)||Math.abs(g.fraction-g.reviewed/g.total)>1e-9)throw Error("Invalid coverage group");
      groups.add(g.key);
    }
    const expected=new Map<string,{total:number;reviewed:number}>();
    for(const t of q.tasks){const group=expected.get(t[d])??{total:0,reviewed:0};
      group.total++;group.reviewed+=t.status==="reviewed"?1:0;expected.set(t[d],group);}
    if(rows.length!==expected.size||rows.some(g=>{const v=expected.get(g.key);
      return !v||v.total!==g.total||v.reviewed!==g.reviewed;}))throw Error("Coverage summary does not match queue");
  }
  const ratios=(d:keyof QueueView["coverage"],key:string)=>{
    const g=q.coverage[d].find(v=>v.key===key);if(!g)throw Error("Missing queue coverage group");return g.fraction;
  };
  for(const t of q.tasks){
    const gap=3-ratios("regional_lead",t.regional_lead)-ratios("speaker_band",t.speaker_band)-ratios("interview",t.interview);
    if(Math.abs(gap-t.coverage_gap)>1e-6)throw Error("Queue priority coverage score differs");
  }
  return q;
}
export function readTask(t:Task):Task {
  if(!t||keys(t)!==taskKeys||!pin(t.package_sha256)||!pin(t.wav_sha256)||t.training_authorized!==false||
      !integer(t.rate)||t.rate<8000||t.rate>96000||![1,2].includes(t.channels)||
      !integer(t.start)||!integer(t.end)||!integer(t.frames)||t.end-t.start!==t.frames||
      t.frames<3*t.rate||t.frames>20*t.rate)throw Error("Invalid listening task");
  return t;
}
export function readDetail(d:Detail,t:Task):Detail {
  if(!d||keys(d)!==taskKeys+",waveform"||Object.keys(t).some(k=>d[k as keyof Task]!==t[k as keyof Task])||
      !Array.isArray(d.waveform)||!d.waveform.length||d.waveform.length>512||d.waveform.some(v=>
        !Array.isArray(v)||v.length!==2||v.some(n=>typeof n!=="number"||!Number.isFinite(n)||n< -1||n>1)||v[0]>v[1]))
    throw Error("Invalid listening detail");
  return d;
}
export function makeAnnotation(task:Task,words:DraftWord[],decision:Decision,evidence:string):Annotation {
  if(!["usable-for-further-review","reject","uncertain"].includes(decision)||!pin(evidence)||
      !Array.isArray(words)||words.length>500||(decision==="usable-for-further-review"&&!words.length))throw Error("Incomplete independent review");
  let last=task.start;
  const rows=words.map(w=>{
    if(typeof w.text!=="string"||!w.text.trim()||Array.from(w.text).length>100||/[\u0000-\u001f\u007f-\u009f\uD800-\uDFFF]/u.test(w.text)||
      (w.text.match(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu)||[]).length!==1||
      !/^[0-9]{1,15}$/.test(w.start)||!/^[0-9]{1,15}$/.test(w.end))throw Error("Invalid word");
    const start=Number(w.start),end=Number(w.end);
    if(!integer(start)||!integer(end)||start<last||end<=start||end>task.end)throw Error("Invalid native word bounds");
    last=end;return {text:w.text,start,end};
  });
  return {schema:"gobshite.decte-independent-review.v1",package_sha256:task.package_sha256,
    listening_evidence_sha256:evidence,independent_of_asr:true,decision,words:rows};
}
export function pythonJson(value:unknown):string {
  if(Array.isArray(value))return "["+value.map(pythonJson).join(", ")+"]";
  if(value!==null&&typeof value==="object")return "{"+Object.keys(value).sort().map(k=>
    JSON.stringify(k)+": "+pythonJson((value as Record<string,unknown>)[k])).join(", ")+"}";
  return JSON.stringify(value);
}
async function sha256(bytes:BufferSource){
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),n=>n.toString(16).padStart(2,"0")).join("");
}
export function validReceipt(r:{package_sha256:string;annotation_sha256:string;review_sha256:string;decision:string;reference_words:number;training_authorized:boolean},
  a:Annotation,expected:string):boolean {
  return !!r&&r.package_sha256===a.package_sha256&&r.annotation_sha256===expected&&pin(r.review_sha256)&&
    r.decision===a.decision&&r.reference_words===a.words.length&&r.training_authorized===false;
}
function draftFrom(task:Task,s:State,pending:boolean):Draft {
  return {schema:"gobshite.decte-panel-draft.v1",package_sha256:task.package_sha256,
    words:s.words,decision:s.decision,evidence:s.evidence,pending};
}
async function storedState(value:Stored,task:Task):Promise<Stored>{
  if(!value||keys(value)!=="annotation,draft,draft_sha256,package_sha256,receipt,training_authorized"||
    value.package_sha256!==task.package_sha256||value.training_authorized!==false||
    (value.draft===null)!==(value.draft_sha256===null))throw Error("Invalid stored review state");
  const d=value.draft;
  if(d!==null){
    if(keys(d)!=="decision,evidence,package_sha256,pending,schema,words"||d.schema!=="gobshite.decte-panel-draft.v1"||
       d.package_sha256!==task.package_sha256||!pin(value.draft_sha256)||typeof d.pending!=="boolean"||
       !["","usable-for-further-review","reject","uncertain"].includes(d.decision)||
       typeof d.evidence!=="string"||d.evidence.length>64||!Array.isArray(d.words)||d.words.length>500||
       d.words.some(w=>!w||keys(w)!=="end,start,text"||typeof w.text!=="string"||w.text.length>100||
          typeof w.start!=="string"||typeof w.end!=="string"||!/^[0-9]{0,15}$/.test(w.start)||!/^[0-9]{0,15}$/.test(w.end))||
       await sha256(new TextEncoder().encode(pythonJson(d)+"\n"))!==value.draft_sha256)throw Error("Draft evidence differs");
  }
  const a=value.annotation;
  if(a!==null){
    const words=a.words.map(w=>({text:w.text,start:String(w.start),end:String(w.end)}));
    const rebuilt=makeAnnotation(task,words,a.decision,a.listening_evidence_sha256);
    if(pythonJson(rebuilt)!==pythonJson(a)||d?.pending&&pythonJson(makeAnnotation(task,d.words,d.decision,d.evidence))!==pythonJson(a))
      throw Error("Stored annotation differs");
    if(value.receipt!==null&&!validReceipt(value.receipt,a,await sha256(new TextEncoder().encode(pythonJson(a)+"\n"))))
      throw Error("Stored receipt differs");
  }else if(value.receipt!==null||d?.pending)throw Error("Missing stored annotation");
  return value;
}
const initial:State={token:"",queue:null,selected:"",detail:null,url:"",current:0,words:[],decision:"",evidence:"",confirmed:false,busy:false,dirty:false,pending:null,receipt:"",notice:"",draftPin:null};

export default class DecteEditor extends React.Component<Record<string,never>,State>{
  state:State={...initial};
  private player:HTMLAudioElement|null=null;
  private controller:AbortController|null=null;
  private blob="";
  private stopAt:number|null=null;
  private attempt:Submission|null=null;
  private intent:Draft|null=null;
  private unload=(e:BeforeUnloadEvent)=>{if(this.state.dirty||this.controller||this.intent){e.preventDefault();e.returnValue="";}};
  componentDidMount(){window.addEventListener("beforeunload",this.unload);}
  componentWillUnmount(){window.removeEventListener("beforeunload",this.unload);this.controller?.abort();this.controller=null;this.clearAudio();}
  private clearAudio(){this.player?.pause();this.stopAt=null;if(this.blob)URL.revokeObjectURL(this.blob);this.blob="";}
  private async api(body:object,signal:AbortSignal){
    const response=await fetch("/api/review",{method:"POST",headers:{"Content-Type":"application/json",Authorization:"Bearer "+this.state.token},
      body:JSON.stringify(body),cache:"no-store",credentials:"omit",signal});
    if(!response.ok)throw Error("Review request failed");
    return response;
  }
  private async run(action:(signal:AbortSignal)=>Promise<void>){
    if(this.controller)return;
    const ctrl=new AbortController();this.controller=ctrl;this.setState({busy:true,notice:""});
    try{await action(ctrl.signal);}catch{if(!ctrl.signal.aborted)this.setState({notice:this.attempt?
      "Submission not confirmed. Your exact annotation is locked; retry without changing it.":
      "Request failed or evidence changed. Check the local task configuration and retry."});}
    finally{if(this.controller===ctrl){this.controller=null;this.setState({busy:false});}}
  }
  private connect=()=>this.run(async signal=>{
    const queue=readQueue(await (await this.api({operation:"decte-queue"},signal)).json());
    if(signal.aborted)return;
    this.setState({queue});
    const next=queue.tasks.find(t=>t.status!=="reviewed")??queue.tasks[0];
    await this.loadTask(next.package_sha256,signal);
  });
  private async loadTask(packageSha:string,signal:AbortSignal){
    const task=readTask(await (await this.api({operation:"decte-task",package_sha256:packageSha},signal)).json());
    if(task.package_sha256!==packageSha)throw Error("Queue task identity differs");
    const bound={package_sha256:task.package_sha256};
    const detail=readDetail(await (await this.api({operation:"decte-detail",...bound},signal)).json(),task);
    const bytes=await (await this.api({operation:"decte-audio",...bound},signal)).arrayBuffer();
    if(bytes.byteLength<44||bytes.byteLength>8*1024*1024||await sha256(bytes)!==task.wav_sha256)throw Error("Audio differs");
    const stored=await storedState(await (await this.api({operation:"decte-draft-load",...bound},signal)).json(),task);
    if(signal.aborted)return;
    this.clearAudio();this.attempt=null;this.intent=null;
    this.blob=URL.createObjectURL(new Blob([bytes],{type:"audio/wav"}));
    this.setState({detail,url:this.blob,current:0,selected:packageSha,words:[],decision:"",evidence:"",
      confirmed:false,dirty:false,pending:null,receipt:"",draftPin:null});
    this.restoreStored(stored);
  }
  private selectTask=(packageSha:string)=>this.run(async signal=>{
    if(this.state.dirty&&!window.confirm("Switch recordings? Unsaved edits will be lost."))return;
    if(this.intent)throw Error("Save or finish the pending submission before switching recordings");
    await this.loadTask(packageSha,signal);
  });
  private async refreshQueue(){
    try{const q=readQueue(await (await this.api({operation:"decte-queue"},new AbortController().signal)).json());
      this.setState({queue:q});}catch{/* The saved review remains authoritative; refresh can be retried on next open. */}
  }
  private restoreStored(stored:Stored){
    const a=stored.annotation,d=stored.draft;
    const pending=a&&!stored.receipt?{operation:"decte-submit" as const,package_sha256:stored.package_sha256,annotation:a}:null;
    this.attempt=pending;this.intent=null;
    this.setState({draftPin:stored.draft_sha256,words:a?a.words.map(w=>({text:w.text,start:String(w.start),end:String(w.end)})):d?.words??[],
      decision:a?.decision??d?.decision??"",evidence:a?.listening_evidence_sha256??d?.evidence??"",
      pending,receipt:stored.receipt?.review_sha256??"",dirty:false,confirmed:false});
  }
  private async persist(draft:Draft,signal:AbortSignal){
    const task=this.state.detail!;
    const expected=await sha256(new TextEncoder().encode(pythonJson(draft)+"\n"));
    const stored=await storedState(await (await this.api({operation:"decte-draft-save",package_sha256:task.package_sha256,
      expected_sha256:this.state.draftPin,draft},signal)).json(),task);
    if(stored.draft_sha256!==expected||pythonJson(stored.draft)!==pythonJson(draft))throw Error("Draft acknowledgement differs");
    return stored;
  }
  private saveDraft=()=>this.run(async signal=>{
    const draft=draftFrom(this.state.detail!,this.state,false);
    const stored=await this.persist(draft,signal);
    if(!signal.aborted){this.restoreStored(stored);void this.refreshQueue();}
  });
  private reloadDraft=()=>this.run(async signal=>{
    const task=this.state.detail!;
    if(this.state.dirty&&!window.confirm("Restore the saved local draft? Unsaved edits will be lost."))return;
    const stored=await storedState(await (await this.api({operation:"decte-draft-load",package_sha256:task.package_sha256},signal)).json(),task);
    if(!signal.aborted)this.restoreStored(stored);
  });
  private change(patch:Partial<Pick<State,"words"|"decision"|"evidence">>){
    if(this.controller||this.attempt||this.state.receipt)return;
    this.setState(s=>({...s,...patch,dirty:true,confirmed:false}));
  }
  private edit(i:number,patch:Partial<DraftWord>){this.change({words:this.state.words.map((w,j)=>j===i?{...w,...patch}:w)});}
  private frame(){const d=this.state.detail;return d?Math.min(d.end,Math.max(d.start,d.start+Math.round(this.state.current*d.rate))):0;}
  private seek(frame:number,end?:number){
    const d=this.state.detail;
    if(!this.player||!d||!integer(frame)||frame<d.start||frame>d.end)return;
    this.stopAt=end===undefined?null:(end-d.start)/d.rate;
    this.player.currentTime=(frame-d.start)/d.rate;this.setState({current:this.player.currentTime});
    if(end!==undefined)void this.player.play().catch(()=>{this.stopAt=null;});
  }
  private submit=()=>this.run(async signal=>{
    const s=this.state,d=s.detail!;
    if(!this.attempt){
      if(!s.confirmed)throw Error("Confirmation required");
      const annotation=makeAnnotation(d,s.words,s.decision,s.evidence);
      const proposed:Submission={operation:"decte-submit",package_sha256:d.package_sha256,annotation};
      if(new TextEncoder().encode(JSON.stringify(proposed)).length>256*1024)throw Error("Annotation too large");
      this.attempt=proposed;
      this.intent=draftFrom(d,s,true);
      this.setState({pending:proposed});
    }
    const request=this.attempt;
    if(this.intent){
      const stored=await this.persist(this.intent,signal);
      if(signal.aborted)return;
      if(pythonJson(stored.annotation)!==pythonJson(request.annotation))throw Error("Stored intent differs");
      this.intent=null;
      this.setState({draftPin:stored.draft_sha256,dirty:false});
      if(stored.receipt){this.restoreStored(stored);return;}
    }
    const expected=await sha256(new TextEncoder().encode(pythonJson(request.annotation)+"\n"));
    if(new TextEncoder().encode(JSON.stringify(request)).length>256*1024)throw Error("Annotation too large");
    const r=await (await this.api(request,signal)).json();
    if(!validReceipt(r,request.annotation,expected))throw Error("Receipt differs");
    if(!signal.aborted){this.attempt=null;this.setState({pending:null,receipt:r.review_sha256,dirty:false,confirmed:false});void this.refreshQueue();}
  });
  private leave=()=>!this.controller&&(!this.state.dirty&&!this.intent||window.confirm("Leave this review? Unsaved edits may be lost. Saved drafts and recorded submission intents remain on the host."));
  render(){
    const s=this.state,d=s.detail,locked=s.busy||!!s.pending||!!s.receipt;
    let valid=false;
    if(d)try{makeAnnotation(d,s.words,s.decision,s.evidence);valid=true;}catch{}
    return <main className="shell decte-review"><header className="topbar"><div className="brand"><span className="brand-mark">G</span><div><strong>GOBSHITE</strong><small>Independent DECTE listening review</small></div></div>
      <nav className="quality-nav"><a href="/" onClick={e=>{if(!this.leave())e.preventDefault();}}>Recording review</a><a href="/decte/quality" onClick={e=>{if(!this.leave())e.preventDefault();}}>Post-listening quality</a></nav></header>
      <div className="heading"><div><p className="eyebrow">DECTE / RESEARCH REVIEW</p><h1>Independent listening</h1><p>Listen and enter words on the original recording clock. Model and publisher transcripts remain hidden.</p></div><span className="mode">No training authorization</span></div>
      {!d?<section className="card login"><h2>Unlock listening task</h2><form onSubmit={e=>{e.preventDefault();void this.connect();}}>
        <label htmlFor="decte-token">Local access token</label><input id="decte-token" type="password" autoComplete="off" minLength={32} maxLength={256} required value={s.token} disabled={s.busy} onChange={e=>this.setState({token:e.target.value})}/>
        <button className="primary" disabled={s.busy||s.token.length<32}>{s.busy?"Verifying source…":"Load review queue"}</button></form></section>:
      <div className="workspace"><aside className="card queue"><h2>Review queue</h2>
        <p className="muted">{s.queue?.tasks.filter(t=>t.status!=="reviewed").length??0} awaiting review or recovery · {s.queue?.tasks.length??0} total</p>
        <div className="decte-queue-list">{s.queue?.tasks.map(t=><button type="button" key={t.package_sha256}
          className={"decte-queue-item"+(s.selected===t.package_sha256?" active":"")} aria-current={s.selected===t.package_sha256?"true":undefined}
          disabled={s.busy||s.selected===t.package_sha256} onClick={()=>void this.selectTask(t.package_sha256)}>
          <strong>{t.interview}</strong><small>{t.regional_lead} · {t.speaker_band==="none"?"0 speakers":t.speaker_band==="one"?"1 speaker":"2+ speakers"} · {t.duration_seconds.toFixed(1)} s</small>
          <small>{t.status==="reviewed"?"Review saved · source replay on open":t.status==="saved-draft"?"Saved draft":t.status==="submission-recovery"?"Submission recovery":"Awaiting review"}</small>
          <small>Priority {t.priority} · {t.priority_reason}</small></button>)}</div>
        <h3>Coverage</h3>
        {(["regional_lead","speaker_band","interview"] as const).map(dimension=><div className="decte-coverage" key={dimension}>
          <strong>{dimension==="regional_lead"?"Regional lead":dimension==="speaker_band"?"Publisher speaker count":"Interview"}</strong>
          {s.queue?.coverage[dimension].map(g=><small key={g.key}>{g.key}: {g.reviewed}/{g.total} reviewed</small>)}</div>)}
        <p className="muted">Regional lead is publisher provenance, not confirmation of a speaker's accent. Saved receipts are source-replayed when opened.</p>
        <hr/>
        <h3>Selected recording</h3><div className="candidate active"><strong>Native recording</strong><small>{(d.frames/d.rate).toFixed(2)} s · {d.rate} Hz · {d.channels===1?"Mono":"Stereo"}</small></div>
        <p className="muted">Original frames</p><p className="mono">{d.start} – {d.end}</p><p className="muted">Package checksum</p><p className="mono" style={{overflowWrap:"anywhere"}}>{d.package_sha256}</p>
        <p className="muted">Verified WAV. Acoustic quality estimates are withheld during independent listening.</p><p>{s.receipt?"Review recorded":s.pending?"Submission unconfirmed":s.dirty?"Unsaved annotation":s.draftPin?"Saved local draft":"Awaiting independent annotation"}</p></aside>
        <section className="inspector"><section className="card"><h2>Native audio</h2>
          <svg className="waveform trim-waveform" viewBox="0 0 1000 120" preserveAspectRatio="none" role="img" aria-label="Recording waveform; click to seek" onClick={e=>{
            const r=e.currentTarget.getBoundingClientRect();if(r.width>0)this.seek(d.start+Math.round(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*d.frames));}}>
            {d.waveform.map((v,i)=><line key={i} x1={i*1000/d.waveform.length} x2={i*1000/d.waveform.length} y1={60-v[1]*55} y2={60-v[0]*55} stroke="#83d8bd"/>)}
            {s.words.map((w,i)=>{const a=Number(w.start),b=Number(w.end);return integer(a)&&integer(b)&&a>=d.start&&b<=d.end&&b>a?
              <rect key={i} x={1000*(a-d.start)/d.frames} width={1000*(b-a)/d.frames} y={0} height={120} fill="#f4c36a" opacity={.22}/>:null;})}
            <line x1={s.current*d.rate*1000/d.frames} x2={s.current*d.rate*1000/d.frames} y1={0} y2={120} stroke="#f4c36a" strokeWidth={2}/></svg>
          <div className="axis"><span>0 s</span><span>{s.current.toFixed(3)} s · frame {this.frame()}</span><span>{(d.frames/d.rate).toFixed(2)} s</span></div>
          <audio ref={el=>{this.player=el;}} src={s.url} controls preload="metadata" onTimeUpdate={e=>{
            const a=e.currentTarget;if(this.stopAt!==null&&a.currentTime>=this.stopAt){a.pause();this.stopAt=null;}this.setState({current:a.currentTime});}}/>
          <h2 style={{marginTop:24}}>Independent words</h2><p>Type one spoken word per row. Set start and end on the original sample clock; playback stopping is approximate.</p>
          <div className="draft-rows">{s.words.map((w,i)=><div className="draft-row" key={i}><span className="draft-index">{i+1}</span>
            <label>Word<input aria-label={"Word "+(i+1)} value={w.text} maxLength={100} disabled={locked} onChange={e=>this.edit(i,{text:e.target.value})}/></label>
            {(["start","end"] as const).map(k=><label key={k}>{k} (frame)<input aria-label={"Word "+(i+1)+" "+k} inputMode="numeric" value={w[k]} maxLength={15} disabled={locked} onChange={e=>this.edit(i,{[k]:e.target.value})}/></label>)}
            <div className="draft-row-actions"><button disabled={locked} onClick={()=>this.edit(i,{start:String(this.frame())})}>Start here</button><button disabled={locked} onClick={()=>this.edit(i,{end:String(this.frame())})}>End here</button>
            <button disabled={!integer(Number(w.start))||!integer(Number(w.end))||Number(w.start)<d.start||Number(w.end)>d.end||Number(w.end)<=Number(w.start)} onClick={()=>this.seek(Number(w.start),Number(w.end))}>Play</button>
            <button disabled={locked} onClick={()=>this.change({words:s.words.filter((_,j)=>j!==i)})}>Remove</button></div></div>)}</div>
          <button disabled={locked||s.words.length>=500} onClick={()=>{const at=String(this.frame());this.change({words:[...s.words,{text:"",start:at,end:at}]});}}>Add word at playhead</button></section>
        <section className="card"><h2>Record independent review</h2><div className="final-fields"><label>Decision<select value={s.decision} disabled={locked} onChange={e=>this.change({decision:e.target.value as Decision})}>
          <option value="">Choose decision</option><option value="usable-for-further-review">Usable for further review</option><option value="reject">Reject</option><option value="uncertain">Uncertain</option></select></label>
          <label>Private listening evidence SHA-256<input value={s.evidence} maxLength={64} disabled={locked} onChange={e=>this.change({evidence:e.target.value})}/></label></div>
          <label className="draft-confirm"><input type="checkbox" checked={s.confirmed} disabled={locked||!valid} onChange={e=>this.setState({confirmed:e.target.checked})}/>I independently listened and annotated without consulting ASR or publisher text.</label>
          <p className="muted">{valid?"Annotation coordinates and required fields are complete.":"Enter a decision, evidence digest and valid nonoverlapping word bounds."}</p>
          <div className="trim-actions"><button disabled={locked||!s.dirty} onClick={()=>void this.saveDraft()}>Save private draft</button>
            <button disabled={s.busy||!!s.pending||!!s.receipt} onClick={()=>void this.reloadDraft()}>Restore saved draft</button></div>
          <button className="primary" disabled={s.busy||!!s.receipt||(!s.pending&&(!valid||!s.confirmed))} onClick={()=>void this.submit()}>{s.pending?"Retry exact submission":"Submit independent review"}</button>
          {s.receipt&&<p className="success" role="status">Review recorded. <span className="mono" style={{overflowWrap:"anywhere"}}>{s.receipt}</span>. Not corpus approval.</p>}</section></section></div>}
      {s.notice&&<p className="notice" role="alert">{s.notice}</p>}
      <footer>Private local research · No corpus admission or training from this screen.</footer></main>;
  }
}
