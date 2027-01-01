"use client";

import {useEffect,useRef,useState} from "react";

type Decision="useful"|"not-useful";
type Task={task_id:string;pcm_sha256:string;reader_id:string;frames:number;rate:number;decision:Decision|null};
type Packet={history_sha256:string;tasks:Task[];training_authorized:false};
type Model={model_sha256:string;cohorts:number;pages:number;eligible_excerpts:number;unreviewed_excerpts:number;unavailable_cohorts:number};
type Scope={model_sha256:string;page:number};
const PIN=/^[0-9a-f]{64}$/;
function validPacket(p:Packet):Packet {
  if(!p||!PIN.test(p.history_sha256)||p.training_authorized!==false||!Array.isArray(p.tasks)||p.tasks.length>320||
      new Set(p.tasks.map(t=>t.task_id)).size!==p.tasks.length||p.tasks.some(t=>
      !PIN.test(t.task_id)||!PIN.test(t.pcm_sha256)||typeof t.reader_id!=="string"||
      t.rate!==16000||t.frames!==128000||![null,"useful","not-useful"].includes(t.decision)))throw Error("Invalid review packet");
  return p;
}
export default function LicensedReview(){
  const [token,setToken]=useState("");
  const [packet,setPacket]=useState<Packet|null>(null);
  const [models,setModels]=useState<Model[]>([]);
  const [scope,setScope]=useState<Scope|null>(null);
  const [pendingOnly,setPendingOnly]=useState(true);
  const [selected,setSelected]=useState<Task|null>(null);
  const [url,setUrl]=useState("");
  const [heard,setHeard]=useState(false);
  const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState("");
  const abort=useRef<AbortController|null>(null);
  const audioUrl=useRef("");
  function clearAudio(){
    if(audioUrl.current)URL.revokeObjectURL(audioUrl.current);
    audioUrl.current="";setUrl("");setHeard(false);
  }
  useEffect(()=>()=>{abort.current?.abort();if(audioUrl.current)URL.revokeObjectURL(audioUrl.current)},[]);
  async function run(action:(signal:AbortSignal)=>Promise<void>){
    if(abort.current)return;
    const controller=new AbortController();abort.current=controller;
    setBusy(true);setNotice("");
    try{await action(controller.signal)}
    catch{if(!controller.signal.aborted)setNotice("Review unavailable. Check local configuration or reload the packet.")}
    finally{if(abort.current===controller){abort.current=null;setBusy(false)}}
  }
  async function api(body:object,signal:AbortSignal){
    const response=await fetch("/api/review",{method:"POST",headers:{"Content-Type":"application/json",
      Authorization:"Bearer "+token},body:JSON.stringify(body),signal,cache:"no-store"});
    if(!response.ok)throw Error("Review unavailable");
    return response;
  }
  function bound(task:Task,p:Packet){return {...(scope??{}),history_sha256:p.history_sha256,task_id:task.task_id,pcm_sha256:task.pcm_sha256}}
  function load(requested:Scope|null=scope){void run(async signal=>{
    clearAudio();setSelected(null);setPacket(null);
    const catalogue=await (await api({operation:"licensed-review-catalogue"},signal)).json();
    if(!catalogue||catalogue.training_authorized!==false||!Array.isArray(catalogue.models)||
       catalogue.models.length>1024||catalogue.models.some((m:Model)=>!PIN.test(m.model_sha256)||
       !Number.isInteger(m.cohorts)||m.cohorts<1||m.cohorts>1024||m.pages!==Math.ceil(m.cohorts/32)||
       !Number.isInteger(m.eligible_excerpts)||m.eligible_excerpts<0||m.eligible_excerpts>m.cohorts*10||
       !Number.isInteger(m.unreviewed_excerpts)||m.unreviewed_excerpts<0||m.unreviewed_excerpts>m.eligible_excerpts||
       !Number.isInteger(m.unavailable_cohorts)||m.unavailable_cohorts<0||m.unavailable_cohorts>m.cohorts)||
       new Set(catalogue.models.map((m:Model)=>m.model_sha256)).size!==catalogue.models.length||
       (catalogue.default_model!==null&&!catalogue.models.some((m:Model)=>m.model_sha256===catalogue.default_model)))
      throw Error("Invalid historical catalogue");
    const found=catalogue.models.find((m:Model)=>m.model_sha256===requested?.model_sha256);
    const next:Scope|null=found&&requested?{...requested,page:Math.min(requested.page,found.pages-1)}:
      catalogue.default_model?{model_sha256:catalogue.default_model,page:0}:null;
    const loaded=validPacket(await (await api({operation:"licensed-review-list",...(next??{})},signal)).json());
    setModels(catalogue.models);setScope(next);setPacket(loaded);
  })}
  function listen(task:Task){if(!packet)return;const p=packet;
    void run(async signal=>{
      clearAudio();setSelected(task);
      const response=await api({operation:"licensed-review-audio",...bound(task,p)},signal);
      const blob=await response.blob();
      if(signal.aborted||blob.size===0||blob.size>400000)throw Error("Unexpected audio");
      audioUrl.current=URL.createObjectURL(blob);setUrl(audioUrl.current);
    });
  }
  function save(decision:Decision){if(!packet||!selected||!heard||!url||selected.decision!==null)return;
    const task=selected,p=packet;
    void run(async signal=>{
      const receipt=await (await api({operation:"licensed-review-save",...bound(task,p),decision,confirmed:true},signal)).json();
      if(receipt.task_id!==task.task_id||receipt.pcm_sha256!==task.pcm_sha256||receipt.decision!==decision||receipt.training_authorized!==false)
        throw Error("Receipt differs");
      setPacket({...p,tasks:p.tasks.map(t=>t.task_id===task.task_id?{...t,decision}:t)});
      setSelected({...task,decision});
      if(scope)setModels(previous=>previous.map(m=>m.model_sha256===scope.model_sha256?{...m,unreviewed_excerpts:Math.max(0,m.unreviewed_excerpts-1)}:m));
      setNotice("Judgment saved for future collection ranking.");
    });
  }
  return <main className="shell"><header className="topbar"><div className="brand"><span className="brand-mark">G</span>
    <div><strong>GOBSHITE</strong><small>Licensed speech excerpt review</small></div></div><a href="/">Recording review</a></header>
    <section><h1>Licensed excerpt usefulness</h1>
      <p>Listen to the verified excerpt and assess its usefulness for regional speech research. Refresh to pick up newly completed preparation jobs. This is not accent confirmation or corpus approval.</p>
      <form onSubmit={e=>{e.preventDefault();load()}}>
        <label htmlFor="licensed-token">Local access token</label>
        <input id="licensed-token" type="password" autoComplete="off" minLength={32} maxLength={256}
          required value={token} disabled={busy} onChange={e=>{clearAudio();setSelected(null);setPacket(null);setModels([]);setScope(null);setToken(e.target.value)}}/>
        <button type="submit" disabled={busy}>{packet?"Refresh review queue":"Load review queue"}</button>
      </form>
      {notice&&<p role="status">{notice}</p>}
      {packet&&<>{scope&&models.length>0&&<section aria-label="Historical queue navigation">
        <label htmlFor="licensed-model">Acoustic model</label>
        <select id="licensed-model" value={scope.model_sha256} disabled={busy} onChange={e=>load({model_sha256:e.target.value,page:0})}>
          {models.map(m=><option key={m.model_sha256} value={m.model_sha256}>{m.model_sha256.slice(0,12)}… · {m.unreviewed_excerpts}/{m.eligible_excerpts} pending</option>)}
        </select>
        <p className="muted">Historical queue counts are advisory metadata estimates; playback and decisions still verify the selected recording.</p>
        {(models.find(m=>m.model_sha256===scope.model_sha256)?.unavailable_cohorts??0)>0&&
          <p role="status">Some historical cohorts are unavailable or have changed metadata. Counts exclude them.</p>}
        <button type="button" disabled={busy||scope.page===0} onClick={()=>load({...scope,page:scope.page-1})}>Previous page</button>
        <span> Page {scope.page+1} of {models.find(m=>m.model_sha256===scope.model_sha256)?.pages??1} </span>
        <button type="button" disabled={busy||scope.page+1>=(models.find(m=>m.model_sha256===scope.model_sha256)?.pages??1)} onClick={()=>load({...scope,page:scope.page+1})}>Next page</button>
      </section>}
        <h2>{packet.tasks.filter(t=>t.decision===null).length} awaiting review on this page</h2>
        <label><input type="checkbox" checked={pendingOnly} onChange={e=>setPendingOnly(e.target.checked)}/> Show unreviewed only</label>
        {!packet.tasks.length&&<p>No eligible completed excerpts. Refresh after preparation finishes.</p>}
        {pendingOnly&&packet.tasks.length>0&&!packet.tasks.some(t=>t.decision===null)&&<p>All excerpts on this page have been reviewed.</p>}
        <ul>{packet.tasks.filter(t=>!pendingOnly||t.decision===null).map(task=><li key={task.task_id}>
          <button type="button" disabled={busy} onClick={()=>listen(task)}>
            Reader {task.reader_id} · {(task.frames/task.rate).toFixed(1)}s · {task.decision??"Pending"} · {task.task_id.slice(0,8)}
          </button>
        </li>)}</ul></>}
      {selected&&<section><h2>Selected excerpt</h2><p>Reader catalogue ID {selected.reader_id}; {selected.frames/selected.rate} seconds.</p>
        {url&&<audio key={url} src={url} controls preload="metadata" onEnded={()=>setHeard(true)}/>}
        {selected.decision===null?<><p>Listen to the complete excerpt before recording your judgment. Decisions are retained and cannot be overwritten here.</p>
          <label><input type="checkbox" checked={heard} disabled={!url||busy} onChange={e=>setHeard(e.target.checked)}/> I listened to the excerpt and am making an independent judgment.</label>
          <div><button disabled={busy||!heard||!url} onClick={()=>save("useful")}>Useful</button>
            <button disabled={busy||!heard||!url} onClick={()=>save("not-useful")}>Not useful</button></div></>:
          <p>Recorded decision: {selected.decision}.</p>}
      </section>}
    </section></main>;
}
