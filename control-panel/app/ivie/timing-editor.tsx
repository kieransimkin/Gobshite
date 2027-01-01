"use client";

import React from "react";

type Task = {task_id:string;audio_sha256:string;rate:number;channels:number;frames:number};
type Span = {start:number;end:number;kind:"word"|"uncertain"|"nonword"};
type Clip = {start:number;end:number;spans:Span[]};
type Row = {task_id:string;audio_sha256:string;status:"pending"|"reviewed"|"unusable";clips:Clip[];reason:string};
type Packet = {packet_sha256:string;tasks:Task[];training_authorized:false};
type Detail = Task & {packet_sha256:string;waveform:[number,number][];transcript:string|null;training_authorized:false};
type State = {token:string;packet:Packet|null;rows:Row[];detail:Detail|null;url:string;current:number;
  evidence:string;confirmed:boolean;dirty:boolean;busy:boolean;notice:string;receipt:string};
const PIN=/^[0-9a-f]{64}$/;
const MAX_BODY=256*1024;
const integer=(n:unknown):n is number=>typeof n==="number"&&Number.isSafeInteger(n)&&n>=0;
const isPin=(v:unknown):v is string=>typeof v==="string"&&v.length===64&&PIN.test(v);
const keys=(v:object)=>Object.keys(v).sort().join(",");
const blank=(task:Task):Row=>({task_id:task.task_id,audio_sha256:task.audio_sha256,status:"pending",clips:[],reason:""});
export function readPacket(p:Packet):Packet {
  if(!p||!isPin(p.packet_sha256)||p.training_authorized!==false||!Array.isArray(p.tasks)||p.tasks.length>32||
      new Set(p.tasks.map(t=>t.task_id)).size!==p.tasks.length||p.tasks.some(t=>
        !isPin(t.task_id)||!isPin(t.audio_sha256)||!integer(t.rate)||t.rate<16000||t.rate>96000||
        ![1,2].includes(t.channels)||!integer(t.frames)||t.frames<3*t.rate))throw Error("Invalid packet");
  return p;
}
export function validClips(clips:Clip[],task:Task):boolean {
  if(!Array.isArray(clips)||!clips.length||clips.length>128)return false;
  let cursor=0;
  return clips.every(c=>{
    if(!integer(c.start)||!integer(c.end)||c.start<cursor||c.end>task.frames||
        c.end-c.start<3*task.rate||c.end-c.start>25*task.rate||!Array.isArray(c.spans)||
        !c.spans.length||c.spans.length>300||!c.spans.some(s=>s.kind==="word"))return false;
    cursor=c.end;
    let previous=c.start;
    return c.spans.every(s=>{
      if(!integer(s.start)||!integer(s.end)||s.start<previous||s.end<=s.start||s.end>c.end||
          !["word","uncertain","nonword"].includes(s.kind))return false;
      previous=s.end;return true;
    });
  });
}
export function readDraft(value:{schema:string;packet_sha256:string;rows:Row[];evidence:string},packet:Packet) {
  if(!value||value.schema!=="gobshite.ivie-timing-draft.v1"||value.packet_sha256!==packet.packet_sha256||
      typeof value.evidence!=="string"||value.evidence.length>2000||!Array.isArray(value.rows)||
      value.rows.length!==packet.tasks.length)throw Error("Draft packet differs");
  for(let i=0;i<packet.tasks.length;i++){
    const r=value.rows[i],t=packet.tasks[i];
    if(!r||keys(r)!=="audio_sha256,clips,reason,status,task_id"||r.task_id!==t.task_id||
        r.audio_sha256!==t.audio_sha256||!["pending","reviewed","unusable"].includes(r.status)||
        typeof r.reason!=="string"||r.reason.length>2000||!Array.isArray(r.clips)||r.clips.length>128||
        r.clips.some(c=>!c||keys(c)!=="end,spans,start"||!integer(c.start)||!integer(c.end)||
          !Array.isArray(c.spans)||c.spans.length>300||c.spans.some(s=>!s||keys(s)!=="end,kind,start"||
            !integer(s.start)||!integer(s.end)||!["word","uncertain","nonword"].includes(s.kind))))throw Error("Invalid draft");
    if(r.status==="reviewed"&&!validClips(r.clips,t)||r.status==="unusable"&&(r.clips.length>0||r.reason.trim().length<20))
      throw Error("Invalid completed task");
  }
  return value;
}
export function makeSubmission(packet:Packet,rows:Row[],evidence:string){
  readDraft({schema:"gobshite.ivie-timing-draft.v1",packet_sha256:packet.packet_sha256,rows,evidence},packet);
  if(!packet.tasks.length||rows.some(r=>r.status==="pending")||evidence.trim().length<20)throw Error("Incomplete review");
  return {schema:"gobshite.ivie-timing-submission.v1",packet_sha256:packet.packet_sha256,
    training_authorized:false,independence_evidence:evidence,tasks:rows.map(r=>{
      const {reason,...row}=r;return r.status==="unusable"?{...row,reason}:row;
    })};
}
function readDetail(d:Detail,t:Task,p:Packet):Detail{
  if(!d||d.packet_sha256!==p.packet_sha256||d.training_authorized!==false||
      (["task_id","audio_sha256","rate","channels","frames"] as const).some(k=>d[k]!==t[k])||
      (d.transcript!==null&&(typeof d.transcript!=="string"||d.transcript.length>100000))||
      !Array.isArray(d.waveform)||!d.waveform.length||d.waveform.length>512||d.waveform.some(v=>
        !Array.isArray(v)||v.length!==2||v.some(n=>typeof n!=="number"||!Number.isFinite(n)||n< -1||n>1)||v[0]>v[1]))
    throw Error("Invalid detail");
  return d;
}
function pythonJson(value:unknown):string {
  if(Array.isArray(value))return "["+value.map(pythonJson).join(", ")+"]";
  if(value!==null&&typeof value==="object")return "{"+Object.keys(value).sort().map(k=>
    JSON.stringify(k)+": "+pythonJson((value as Record<string,unknown>)[k])).join(", ")+"}";
  return JSON.stringify(value);
}
async function sha256(bytes:BufferSource){
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),n=>n.toString(16).padStart(2,"0")).join("");
}
const initial:State={token:"",packet:null,rows:[],detail:null,url:"",current:0,evidence:"",confirmed:false,
  dirty:false,busy:false,notice:"",receipt:""};
export default class IvieTimingPage extends React.Component<Record<string,never>,State>{
  state:State={...initial};
  private player:HTMLAudioElement|null=null;
  private controller:AbortController|null=null;
  private blob="";
  private stopAt:number|null=null;
  private unload=(e:BeforeUnloadEvent)=>{if(this.state.dirty||this.controller){e.preventDefault();e.returnValue="";}};
  componentDidMount(){window.addEventListener("beforeunload",this.unload);}
  componentWillUnmount(){window.removeEventListener("beforeunload",this.unload);this.controller?.abort();this.controller=null;this.clearAudio();}
  private clearAudio(){this.player?.pause();this.stopAt=null;if(this.blob)URL.revokeObjectURL(this.blob);this.blob="";}
  private async api(body:object,signal:AbortSignal){
    const response=await fetch("/api/review",{method:"POST",headers:{"Content-Type":"application/json",
      Authorization:"Bearer "+this.state.token},body:JSON.stringify(body),cache:"no-store",credentials:"omit",signal});
    if(!response.ok)throw Error("Review request failed");
    return response;
  }
  private async run(action:(signal:AbortSignal)=>Promise<void>){
    if(this.controller)return;
    const ctrl=new AbortController();this.controller=ctrl;this.setState({busy:true,notice:""});
    try{await action(ctrl.signal);}catch{if(!ctrl.signal.aborted)this.setState({notice:"Review request failed or evidence changed. Check configuration and retry."});}
    finally{if(this.controller===ctrl){this.controller=null;this.setState({busy:false});}}
  }
  private connect=()=>this.run(async signal=>{
    const p=readPacket(await (await this.api({operation:"ivie-packet"},signal)).json());
    if(!signal.aborted)this.setState({packet:p,rows:p.tasks.map(blank)});
  });
  private open=(task:Task)=>this.run(async signal=>{
    const p=this.state.packet!;
    this.clearAudio();this.setState({detail:null,url:"",current:0});
    const bound={packet_sha256:p.packet_sha256,task_id:task.task_id};
    const d=readDetail(await (await this.api({operation:"ivie-detail",...bound},signal)).json(),task,p);
    const response=await this.api({operation:"ivie-audio",...bound},signal);
    const bytes=await response.arrayBuffer();
    if(bytes.byteLength<44||bytes.byteLength>8*1024*1024)throw Error("Invalid audio size");
    const hash=await sha256(bytes);
    if(hash!==task.audio_sha256)throw Error("Changed audio");
    if(signal.aborted)return;
    this.blob=URL.createObjectURL(new Blob([bytes],{type:"audio/wav"}));
    this.setState({detail:d,url:this.blob,current:0});
  });
  private edit(id:string,change:(r:Row)=>Row){
    if(this.controller)return;
    this.setState(s=>({rows:s.rows.map(r=>r.task_id===id?change(r):r),dirty:true,confirmed:false,receipt:""}));
  }
  private clip(id:string,index:number,change:(c:Clip)=>Clip){
    this.edit(id,r=>({...r,status:"pending",clips:r.clips.map((c,i)=>i===index?change(c):c)}));
  }
  private seek(frame:number,end?:number){
    const d=this.state.detail;
    if(!this.player||!d||!integer(frame)||frame>d.frames)return;
    this.stopAt=end===undefined?null:end/d.rate;
    this.player.currentTime=frame/d.rate;this.setState({current:frame/d.rate});
    if(end!==undefined)void this.player.play().catch(()=>{this.stopAt=null;});
  }
  private download=()=>{
    if(!this.state.packet)return;
    const draft={schema:"gobshite.ivie-timing-draft.v1",packet_sha256:this.state.packet.packet_sha256,
      rows:this.state.rows,evidence:this.state.evidence};
    const body=JSON.stringify(draft,null,2);
    if(new TextEncoder().encode(body).length>MAX_BODY){this.setState({notice:"Draft exceeds size limit."});return;}
    const url=URL.createObjectURL(new Blob([body],{type:"application/json"}));
    const a=document.createElement("a");a.href=url;a.download="ivie-timing-draft.json";a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
    this.setState({notice:"Draft export requested. Keep the private file; no server submission has occurred."});
  };
  private restore=async(file:File)=>{
    const p=this.state.packet;
    if(!p||this.controller||file.size>MAX_BODY||this.state.dirty&&!window.confirm("Replace current edits with this private draft?"))return;
    await this.run(async signal=>{
      const d=readDraft(JSON.parse(await file.text()),p);
      if(!signal.aborted)this.setState({rows:d.rows,evidence:d.evidence,dirty:true,confirmed:false,receipt:""});
    });
  };
  private submit=()=>this.run(async signal=>{
    const p=this.state.packet!;
    if(!this.state.confirmed)throw Error("Confirmation required");
    const submission=makeSubmission(p,this.state.rows,this.state.evidence);
    const request={operation:"ivie-submit",packet_sha256:p.packet_sha256,submission};
    if(new TextEncoder().encode(JSON.stringify(request)).length>MAX_BODY)throw Error("Submission too large");
    const expectedName="timing-submission-"+await sha256(new TextEncoder().encode(pythonJson(submission)))+".json";
    const receipt=await (await this.api(request,signal)).json();
    if(!receipt||receipt.submission!==expectedName||
        receipt.tasks!==p.tasks.length||receipt.clips!==submission.tasks.reduce((n,r)=>n+r.clips.length,0)||
        receipt.excluded!==submission.tasks.filter(r=>r.status==="unusable").length||
        receipt.training_authorized!==false||receipt.qualification_passed!==false)throw Error("Receipt differs");
    if(!signal.aborted)this.setState({receipt:receipt.submission,dirty:false,confirmed:false});
  });
  private leave=()=>!this.controller&&(!this.state.dirty||window.confirm("Leave this workspace? Export a private draft first to retain edits."));
  render(){
    const s=this.state,p=s.packet,d=s.detail,r=d?s.rows.find(row=>row.task_id===d.task_id):undefined;
    const ready=!!p&&p.tasks.length>0&&s.rows.every((row,i)=>row.status==="reviewed"?validClips(row.clips,p.tasks[i]):
      row.status==="unusable"&&row.clips.length===0&&row.reason.trim().length>=20);
    return <main className="shell ivie-timing"><header className="topbar"><div className="brand"><span className="brand-mark">G</span><div><strong>GOBSHITE</strong><small>Independent IViE timing review</small></div></div>
      <a href="/" onClick={e=>{if(!this.leave())e.preventDefault();}}>Recording review</a></header>
      <div className="heading"><div><p className="eyebrow">HELD-OUT REFERENCE / WORD TIMING</p><h1>Independent timing review</h1><p>Listen and mark native sample boundaries without viewing model predictions or prominence annotations.</p></div><span className="mode">No training authorization</span></div>
      {!p?<section className="card login"><h2>Unlock blinded packet</h2><form onSubmit={e=>{e.preventDefault();void this.connect();}}>
        <label htmlFor="ivie-token">Local access token</label><input id="ivie-token" type="password" autoComplete="off" minLength={32} maxLength={256} required value={s.token} onChange={e=>this.setState({token:e.target.value})}/>
        <button className="primary" disabled={s.busy||s.token.length<32}>Load review tasks</button></form></section>:
      <div className="workspace"><aside className="card queue"><h2>Review tasks</h2><p>{s.rows.filter(row=>row.status!=="pending").length} / {p.tasks.length} accounted for</p>
        <div className="queue-list">{p.tasks.map((t,i)=><button className={"candidate "+(d?.task_id===t.task_id?"active":"")} key={t.task_id} disabled={s.busy} onClick={()=>void this.open(t)}>
          <strong>Recording {i+1}</strong><small>{(t.frames/t.rate).toFixed(2)} s · {t.rate} Hz · {s.rows[i].status}</small></button>)}</div>
        <div className="trim-actions"><button disabled={s.busy} onClick={this.download}>Export private draft</button><label>Restore draft <input type="file" accept="application/json,.json" disabled={s.busy} onChange={e=>{const f=e.target.files?.[0];e.target.value="";if(f)void this.restore(f);}}/></label></div>
        <p className="muted">Draft files stay local. Export before closing this page.</p></aside>
        <section className="inspector">{d&&r?<section className="card"><h2>Native recording</h2><p className="mono">{d.rate} Hz · {d.frames} samples · SHA-256 verified</p>
          <svg className="waveform trim-waveform" viewBox="0 0 1000 120" preserveAspectRatio="none" role="img" aria-label="Recording waveform; click to seek" onClick={e=>{
            const rect=e.currentTarget.getBoundingClientRect();this.seek(Math.max(0,Math.min(d.frames,Math.round((e.clientX-rect.left)/rect.width*d.frames))));}}>
            {d.waveform.map((v,i)=><line key={i} x1={i*1000/d.waveform.length} x2={i*1000/d.waveform.length} y1={60-v[1]*55} y2={60-v[0]*55} stroke="#83d8bd"/>)}
            {r.clips.map((c,i)=><rect key={i} x={1000*c.start/d.frames} width={Math.max(0,1000*(c.end-c.start)/d.frames)} y={0} height={120} fill="#f4c36a" opacity={.15}/>)}
            <line x1={s.current*d.rate*1000/d.frames} x2={s.current*d.rate*1000/d.frames} y1={0} y2={120} stroke="#f4c36a" strokeWidth={2}/></svg>
          <div className="axis"><span>0 s</span><span>{s.current.toFixed(3)} s / sample {Math.round(s.current*d.rate)}</span><span>{(d.frames/d.rate).toFixed(2)} s</span></div>
          <audio ref={el=>{this.player=el;}} src={s.url} controls preload="metadata" onTimeUpdate={e=>{
            const a=e.currentTarget;if(this.stopAt!==null&&a.currentTime>=this.stopAt){a.pause();this.stopAt=null;}
            this.setState({current:a.currentTime});}}/>
          <details><summary>Untimed publisher transcript</summary><p style={{whiteSpace:"pre-wrap"}}>{d.transcript??"Not available"}</p></details>
          <h2>Reviewed clips</h2><p>Select 3–25 seconds, then enter exact word starts and ends. Playback stops approximately at the selected end; saved coordinates are integer samples.</p>
          {r.clips.map((c,i)=><fieldset className="acoustic-interval" key={i}><legend>Clip {i+1}</legend>
            <div className="trim-fields">{(["start","end"] as const).map(k=><label key={k}>Clip {k} (sample)<input type="number" min={0} max={d.frames} step={1} value={c[k]} disabled={s.busy} onChange={e=>{const n=Math.max(0,Math.round(Number(e.currentTarget.value)||0));this.clip(r.task_id,i,v=>({...v,[k]:n}));}}/></label>)}</div>
            <div className="trim-actions"><button disabled={s.busy||c.end<=c.start||c.end>d.frames} onClick={()=>this.seek(c.start,c.end)}>Play clip</button><button disabled={s.busy} onClick={()=>this.edit(r.task_id,v=>({...v,status:"pending",clips:v.clips.filter((_,j)=>j!==i)}))}>Remove clip</button></div>
            {c.spans.map((w,j)=><div className="draft-row" key={j}><span>{j+1}</span><label>Kind<select value={w.kind} disabled={s.busy} onChange={e=>{const kind=e.currentTarget.value as Span["kind"];this.clip(r.task_id,i,v=>({...v,spans:v.spans.map((x,k)=>k===j?{...x,kind}:x)}));}}><option value="word">Word</option><option value="uncertain">Uncertain</option><option value="nonword">Nonword</option></select></label>
              {(["start","end"] as const).map(k=><label key={k}>{k} (sample)<input type="number" min={0} max={d.frames} step={1} value={w[k]} disabled={s.busy} onChange={e=>{const value=Math.max(0,Math.round(Number(e.currentTarget.value)||0));this.clip(r.task_id,i,v=>({...v,spans:v.spans.map((x,n)=>n===j?{...x,[k]:value}:x)}));}}/></label>)}
              <div className="draft-row-actions"><button disabled={s.busy} onClick={()=>this.clip(r.task_id,i,v=>({...v,spans:v.spans.map((x,n)=>n===j?{...x,start:Math.round(s.current*d.rate)}:x)}))}>Start here</button><button disabled={s.busy} onClick={()=>this.clip(r.task_id,i,v=>({...v,spans:v.spans.map((x,n)=>n===j?{...x,end:Math.round(s.current*d.rate)}:x)}))}>End here</button><button disabled={s.busy||w.end<=w.start||w.end>d.frames} onClick={()=>this.seek(w.start,w.end)}>Play</button><button disabled={s.busy} onClick={()=>this.clip(r.task_id,i,v=>({...v,spans:v.spans.filter((_,n)=>n!==j)}))}>Remove</button></div></div>)}
            <button disabled={s.busy||c.spans.length>=300} onClick={()=>this.clip(r.task_id,i,v=>{const at=Math.max(v.start,Math.min(v.end,Math.round(s.current*d.rate)));return {...v,spans:[...v.spans,{start:at,end:at,kind:"word"}]};})}>Add blank word span at playhead</button>
          </fieldset>)}
          <div className="trim-actions"><button disabled={s.busy||r.clips.length>=128} onClick={()=>this.edit(r.task_id,v=>{const at=Math.round(s.current*d.rate);return {...v,status:"pending",clips:[...v.clips,{start:at,end:at,spans:[]}]};})}>Add blank clip at playhead</button>
            <button className="primary" disabled={s.busy||!validClips(r.clips,d)} onClick={()=>this.edit(r.task_id,v=>({...v,status:"reviewed"}))}>Mark recording reviewed</button></div>
          <label>Unusable reason <input value={r.reason} maxLength={2000} disabled={s.busy} onChange={e=>{const reason=e.currentTarget.value;this.edit(r.task_id,v=>({...v,status:"pending",reason}));}}/></label>
          <button disabled={s.busy||r.reason.trim().length<20} onClick={()=>{if(!r.clips.length||window.confirm("Remove all clips and mark this recording unusable?"))this.edit(r.task_id,v=>({...v,status:"unusable",clips:[]}));}}>Mark unusable</button>
          <p className="muted">Current status: {r.status}. {validClips(r.clips,d)?"Clip intervals valid.":"No complete valid clip inventory."}</p></section>:<section className="card placeholder"><h2>{s.busy?"Verifying audio…":"Select a recording"}</h2></section>}
        <section className="card"><h2>Submit independent review</h2><label>Independence evidence <input style={{width:"100%"}} value={s.evidence} maxLength={2000} disabled={s.busy} onChange={e=>this.setState({evidence:e.target.value,dirty:true,confirmed:false,receipt:""})}/></label>
          <label className="draft-confirm"><input type="checkbox" checked={s.confirmed} disabled={s.busy||!ready||s.evidence.trim().length<20} onChange={e=>this.setState({confirmed:e.target.checked})}/>I independently reviewed these timings without consulting prominence labels or model predictions.</label>
          <button className="primary" disabled={s.busy||!ready||!s.confirmed||s.evidence.trim().length<20} onClick={()=>void this.submit()}>Submit reviewed packet</button>
          {s.receipt&&<p className="success" role="status">Accepted structural review: <span className="mono">{s.receipt}</span>. Not benchmark qualification.</p>}</section></section></div>}
      {s.notice&&<p role="alert" className="notice">{s.notice}</p>}
      <footer>Private local review · No training or corpus approval from this screen.</footer></main>;
  }
}
