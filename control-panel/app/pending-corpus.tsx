import React from "react";
import {readCorpusPage,readCorpusDetail,relativeSeconds,verifyCorpusWave} from "../lib/pending-corpus.mjs";

type Page={clip_ids:string[];next_after:string|null};
type Audio={sample_rate:number;channels:number;frames:number;source_frames:[number,number];pcm_sha256:string};
type Word={text:string;start:number;end:number;confidence:number;phones:string[]};
type Quality={start:number;end:number;speech_quality:number;clean_background:number;overlap:number;music:number;clipped:number;bandwidth_hz:number;aligned:boolean};
type Detail={clip_id:string;audio:Audio;transcript:string;words:Word[];quality_intervals:Quality[];
  origin:{source_id:string;source_kind:string;publisher:string;received_utc:string;capture_receipt_sha256:string};
  context_inventory:{field:string;status:string;interval:[number,number]|null}[];
  qualification_sha256:string;pipeline_sha256:string};
type Props={api:(payload:object,signal:AbortSignal)=>Promise<Response>};
type State={page:Page|null;selected:string|null;detail:Detail|null;busy:boolean;error:string;url:string;current:number};
const pct=(n:number)=>(n*100).toFixed(1)+"%";
const span=(a:number,b:number)=>"["+a.toLocaleString()+", "+b.toLocaleString()+")";

export default class PendingCorpus extends React.Component<Props,State> {
  state:State={page:null,selected:null,detail:null,busy:false,error:"",url:"",current:0};
  private controller:AbortController|null=null;
  private blob="";
  private player=React.createRef<HTMLAudioElement>();
  componentDidMount(){this.loadPage(null);}
  componentWillUnmount(){this.controller?.abort();this.releaseAudio();}
  private releaseAudio(){
    this.player.current?.pause();
    if(this.blob)URL.revokeObjectURL(this.blob);
    this.blob="";
  }
  private clearClip(){
    this.releaseAudio();
    this.setState({detail:null,url:"",current:0});
  }
  private async run(work:(signal:AbortSignal)=>Promise<void>){
    if(this.controller)return;
    const controller=new AbortController();
    this.controller=controller;
    this.setState({busy:true,error:""});
    try {await work(controller.signal);}
    catch {if(!controller.signal.aborted)this.setState({error:"Pending corpus evidence is unavailable or has changed. Refresh the queue or select the clip again."});}
    finally {if(this.controller===controller){this.controller=null;if(!controller.signal.aborted)this.setState({busy:false});}}
  }
  private loadPage(after:string|null){
    if(this.controller)return;
    this.clearClip();this.setState({page:null,selected:null});
    void this.run(async signal=>{
      const response=await this.props.api({operation:"corpus-list",after},signal);
      const page=readCorpusPage(await response.json(),after) as Page;
      if(!signal.aborted)this.setState({page});
    });
  }
  private open(key:string){
    if(this.controller)return;
    this.clearClip();this.setState({selected:key});
    void this.run(async signal=>{
      const response=await this.props.api({operation:"corpus-detail",clip_id:key},signal);
      const detail=readCorpusDetail(await response.json(),key) as Detail;
      if(!signal.aborted)this.setState({detail});
    });
  }
  private listen(){
    const detail=this.state.detail;
    if(this.controller||!detail)return;
    this.releaseAudio();this.setState({url:"",current:0});
    void this.run(async signal=>{
      try {
        const response=await this.props.api({operation:"corpus-audio",clip_id:detail.clip_id},signal);
        const bytes=await verifyCorpusWave(await response.arrayBuffer(),detail.audio);
        if(signal.aborted)return;
        this.blob=URL.createObjectURL(new Blob([bytes],{type:"audio/wav"}));
        this.setState({url:this.blob});
      } catch(error) {
        if(!signal.aborted)this.clearClip();
        throw error;
      }
    });
  }
  render(){
    const {page,selected,detail,busy,error,url,current}=this.state;
    const a=detail?.audio;
    return <section className="corpus-view" aria-label="Pending corpus inspector">
      <div className="workspace">
        <aside className="card queue" aria-label="Pending clips">
          <div className="section-head"><div><p className="eyebrow">RESEARCH REGISTRY</p><h2>Pending clips</h2></div>
            <button className="quiet" disabled={busy} onClick={()=>this.loadPage(null)}>Refresh corpus</button></div>
          <p className="queue-meta">{page?page.clip_ids.length+" pending on this page":busy?"Checking registry…":"No page loaded"}</p>
          <div className="queue-list">{page?.clip_ids.map(key=><button key={key} disabled={busy} aria-label={"Inspect clip "+key}
            className={"candidate "+(key===selected?"active":"")} onClick={()=>this.open(key)}>
            <strong>Pending final review</strong><small className="mono">{key.slice(0,16)}…</small></button>)}</div>
          {page&&!page.clip_ids.length&&<p>No pending clips on this page.</p>}
          <div className="queue-foot"><button disabled={busy} onClick={()=>this.loadPage(null)}>First page</button>
            <button disabled={busy||!page?.next_after} onClick={()=>{if(page?.next_after)this.loadPage(page.next_after);}}>Next page →</button></div>
        </aside>
        <div className="inspector">
          {error&&<div role="alert" className="notice">{error}</div>}
          {!detail||!a?<section className="card placeholder"><h2>{busy?"Verifying corpus evidence…":"Select a pending clip"}</h2>
            <p>Inspect the exact staged audio and independently reviewed evidence before final approval.</p></section>:
          <>
            <section className="card recording"><p className="eyebrow">STAGED RECORDING · PENDING FINAL REVIEW</p><h2>{detail.origin.publisher}</h2>
              <p className="mono corpus-digest">{detail.clip_id}</p>
              <div className="chips"><span>{(a.frames/a.sample_rate).toFixed(3)} s</span><span>{a.sample_rate.toLocaleString()} Hz native</span>
                <span>{a.channels===1?"Mono":"Stereo"}</span><span>PCM16</span></div>
              <p className="mono">Original source frames {span(...a.source_frames)}</p>
              {url?<audio src={url} ref={this.player} controls preload="metadata" aria-label="Pending clip audio"
                onTimeUpdate={e=>this.setState({current:e.currentTarget.currentTime})}/>:
                <button className="primary" disabled={busy} onClick={()=>this.listen()}>Load verified clip audio</button>}
              <p className="muted">{url?"Native WAV and PCM digest verified.":"Audio is only loaded on request."} Inspection does not approve, export or authorize training.</p>
            </section>
            <section className="card"><p className="eyebrow">INDEPENDENT REVIEW EVIDENCE</p><h2>Reviewed transcript and phones</h2>
              <p className="corpus-transcript">{detail.transcript}</p>
              <p className="muted">Select a reviewed word to seek in the verified clip. Phone sequences are not phone-level time alignments.</p>
              <div className="corpus-table"><table><thead><tr><th>Word</th><th>Source frames</th><th>Confidence</th><th>Phones</th></tr></thead>
                <tbody>{detail.words.map((w,i)=>{
                  const active=current>=relativeSeconds(w.start,a)&&current<relativeSeconds(w.end,a);
                  return <tr key={i} className={url&&active?"current-word":""}><td><button disabled={!url||busy} onClick={()=>{if(this.player.current)this.player.current.currentTime=relativeSeconds(w.start,a);}}>{w.text}</button></td>
                    <td className="mono">{span(w.start,w.end)}</td><td>{pct(w.confidence)}</td><td>{w.phones.join(" · ")||"Unknown"}</td></tr>;
                })}</tbody></table></div>
              {!detail.words.length&&<p>No reviewed word evidence returned.</p>}
            </section>
            <section className="card"><h2>Acoustic evidence</h2>
              <p className="muted">Reviewed interval measurements retain their original source clocks and can extend beyond the final clip.</p>
              <div className="corpus-table"><table><thead><tr><th>Source frames</th><th>Speech</th><th>Clean</th><th>Overlap</th><th>Music</th><th>Clipped</th><th>Bandwidth</th><th>Aligned</th></tr></thead>
                <tbody>{detail.quality_intervals.map((q,i)=><tr key={i}><td className="mono">{span(q.start,q.end)}</td>
                  <td>{pct(q.speech_quality)}</td><td>{pct(q.clean_background)}</td><td>{pct(q.overlap)}</td><td>{pct(q.music)}</td><td>{pct(q.clipped)}</td>
                  <td>{q.bandwidth_hz.toLocaleString()} Hz</td><td>{q.aligned?"Yes":"No"}</td></tr>)}</tbody></table></div>
              {!detail.quality_intervals.length&&<p>No quality intervals returned.</p>}
            </section>
            <section className="card"><h2>Capture and context evidence</h2>
              <div className="metric"><span>Source</span><strong>{detail.origin.source_id} · {detail.origin.source_kind}</strong></div>
              <div className="metric"><span>Received (UTC)</span><strong>{detail.origin.received_utc}</strong></div>
              {([["Capture receipt",detail.origin.capture_receipt_sha256],["Qualification",detail.qualification_sha256],
                 ["Pipeline",detail.pipeline_sha256],["Native PCM",a.pcm_sha256]] as const).map(([label,digest])=>
                <div className="metric" key={label}><span>{label}</span><strong className="mono corpus-digest">{digest}</strong></div>)}
              <h3>Context inventory</h3><div className="corpus-table"><table><thead><tr><th>Field</th><th>Evidence status</th><th>Source frames</th></tr></thead>
                <tbody>{detail.context_inventory.map((r,i)=><tr key={i}><td>{r.field}</td><td>{r.status}</td><td>{r.interval?span(...r.interval):"Untimed"}</td></tr>)}</tbody></table></div>
              <p className="muted">Context values and private proof references remain on the host. Consult the underlying authorized evidence for final review.</p>
            </section>
          </>}
        </div>
      </div>
    </section>;
  }
}
