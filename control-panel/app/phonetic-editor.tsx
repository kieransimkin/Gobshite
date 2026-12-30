import React from "react";
import { validRows, replaceWord, samePhones, validSymbol } from "../lib/phonetic-storage.mjs";
import type { SavedDraft } from "./transcript-draft";

type Range={start:number;end:number};
export type Phone=Range & {phone:string};
export type PhoneRow={word_index:number;status:"annotated"|"uncertain";phones:Phone[]};
export type SavedPhones={draft_sha256:string;record:{revision:number;rows:PhoneRow[];human_confirmation_declared:boolean;transcript_sha256:string}};
export type HypothesisWindow=Range & {word_index:number;status:string};
export type Hypotheses={status:string;words:HypothesisWindow[]};
export type Variants={word:HypothesisWindow;variants:{phones:string[];status:string;intervals:Phone[]}[]};

type Props={transcript:SavedDraft; saved:SavedPhones|null; range:Range|null; disabled:boolean; audioLoaded:boolean;
  onSelect:(r:Range)=>void;onSave:(rows:PhoneRow[],confirmed:boolean)=>void;onRestore:()=>void;onDirty:(dirty:boolean)=>void};
type State={rows:PhoneRow[];confirmed:boolean;index:number;symbol:string};

export default class PhoneticEditor extends React.Component<Props,State> {
  state:State={rows:this.props.saved?.record.rows??[],confirmed:this.props.saved?.record.human_confirmation_declared??false,index:0,symbol:""};
  componentDidUpdate(previous:Props,state:State) {
    const before=!samePhones(state.rows,state.confirmed,previous.saved);
    const after=!samePhones(this.state.rows,this.state.confirmed,this.props.saved);
    if(before!==after)this.props.onDirty(after);
  }
  private update(phones:Phone[],uncertain=false) {
    this.setState(s=>({rows:replaceWord(s.rows,s.index,phones,uncertain) as PhoneRow[],confirmed:false}));
  }
  render() {
    const {transcript,saved,range,disabled,audioLoaded,onSelect,onSave,onRestore}=this.props;
    const {rows,confirmed,index,symbol}=this.state;
    const words=transcript.record.rows;
    const word=words[index],wordRange={start:Number(word.start),end:Number(word.end)};
    const row=rows.find(r=>r.word_index===index),phones=row?.phones??[];
    const dirty=!samePhones(rows,confirmed,saved),canSave=validRows(rows,confirmed,words),canConfirm=validRows(rows,true,words);
    const candidate=range&&validSymbol(symbol)?{start:range.start,end:range.end,phone:symbol}:null;
    const added=candidate?[...phones,candidate].sort((a,b)=>a.start-b.start):null;
    const validEdit=(next:Phone[])=>validRows(replaceWord(rows,index,next),false,words);
    return <section className="card phonetic-editor" aria-labelledby="phonetic-heading">
      <p className="eyebrow">INDEPENDENT PRONUNCIATION ANNOTATION</p>
      <h2 id="phonetic-heading">Phonetic annotation</h2>
      <p>Bound to saved transcript revision {transcript.record.revision}. Enter the sounds actually heard, including regional variants. No model labels are copied automatically.</p>
      <p className="mono">{rows.length}/{words.length} words accounted for · {rows.filter(r=>r.status==="uncertain").length} uncertain</p>
      <label>Reviewed word<select aria-label="Reviewed word" value={index} disabled={disabled} onChange={e=>this.setState({index:Number(e.target.value),symbol:""})}>
        {words.map((w,i)=><option key={i} value={i}>{i+1}. {w.text} — {rows.find(r=>r.word_index===i)?.status??"unassessed"}</option>)}
      </select></label>
      <p className="mono">Word frames [{wordRange.start}, {wordRange.end})</p>
      <div className="draft-tools">
        <button disabled={disabled} onClick={()=>onSelect(wordRange)}>Select reviewed word on waveform</button>
        <button disabled={disabled||row?.status==="uncertain"} onClick={()=>this.update([],true)}>Mark word uncertain</button>
        <button disabled={disabled||!row} onClick={()=>this.update([])}>Clear word annotation</button>
      </div>
      <div className="phonetic-add">
        <label>Phone symbol<input aria-label="Phone symbol" value={symbol} maxLength={64} disabled={disabled} onChange={e=>this.setState({symbol:e.target.value})}/></label>
        <button disabled={disabled||!added||!validEdit(added)} onClick={()=>{if(added&&validEdit(added)){this.update(added);this.setState({symbol:""});}}}>Add phone from waveform</button>
      </div>
      <p className="muted">{range?"Selected frames ["+range.start+", "+range.end+")":"Select exact frames in the waveform above."} Phone intervals must stay within the reviewed word and cannot overlap.</p>
      {phones.map((p,i)=><div className="phone-row" key={i}>
        <label>Phone {i+1}<input aria-label={"Phone "+(i+1)} value={p.phone} maxLength={64} disabled={disabled}
          onChange={e=>this.update(phones.map((old,j)=>j===i?{...old,phone:e.target.value}:old))}/></label>
        <span className="mono">[{p.start}, {p.end})</span>
        <div className="draft-tools">
          <button disabled={disabled} onClick={()=>onSelect(p)}>Select phone {i+1}</button>
          <button disabled={disabled||!range||!validEdit(phones.map((old,j)=>j===i?{...old,start:range.start,end:range.end}:old))}
            onClick={()=>{if(range)this.update(phones.map((old,j)=>j===i?{...old,start:range.start,end:range.end}:old));}}>Use waveform for phone {i+1}</button>
          <button disabled={disabled} onClick={()=>this.update(phones.filter((_,j)=>j!==i))}>Remove phone {i+1}</button>
        </div>
      </div>)}
      {!canSave&&<p className="muted">Correct invalid or empty phone symbols before saving.</p>}
      <label className="draft-confirm"><input type="checkbox" checked={confirmed} disabled={disabled||!canConfirm||(!audioLoaded&&!confirmed)}
        onChange={e=>this.setState({confirmed:e.target.checked})}/>I listened and accounted for every reviewed word.</label>
      <p className="muted">Uncertainty and gaps remain unqualified. A confirmation is a declaration, not verified pronunciation or corpus approval.</p>
      <div className="draft-save"><p className="mono" aria-live="polite">{dirty?"Unsaved phonetic changes":saved?"Saved phonetic revision "+saved.record.revision:"No saved phonetic draft"}</p>
        <div className="draft-tools"><button className="primary" disabled={disabled||!dirty||!canSave} onClick={()=>onSave(rows,confirmed)}>Save phonetic draft</button>
          <button disabled={disabled} onClick={onRestore}>Restore latest phonetic draft</button></div>
      </div>
    </section>;
  }
}

export function PhoneHypotheses({list,variants,disabled,onLoad,onInspect,onSelect}:{list:Hypotheses|null;variants:Variants|null;disabled:boolean;onLoad:()=>void;onInspect:(w:HypothesisWindow)=>void;onSelect:(r:Range)=>void}) {
  return <section className="card" aria-labelledby="phone-hypotheses-heading">
    <p className="eyebrow">STEMLAB MODEL EVIDENCE</p><h2 id="phone-hypotheses-heading">Original pronunciation alternatives</h2>
    <p className="muted">Original hypothesis windows are independent of corrected word indices. Inspect and listen; these labels are not verified.</p>
    <button disabled={disabled} onClick={onLoad}>Load pronunciation hypotheses</button>
    {list?.status==="unavailable"&&<p>No pronunciation hypotheses available for this candidate.</p>}
    {!!list?.words.length&&<label>Original hypothesis window<select aria-label="Original hypothesis window" disabled={disabled}
      value={variants?.word.word_index??""} onChange={e=>{const word=list.words.find(w=>String(w.word_index)===e.target.value);if(word)onInspect(word);}}>
      <option value="" disabled>Choose original window</option>
      {list.words.map(w=><option key={w.word_index} value={w.word_index}>{w.word_index+1}. [{w.start}, {w.end}) — {w.status}</option>)}
    </select></label>}
    {variants&&<div className="phone-variants">
      <button disabled={disabled} onClick={()=>onSelect(variants.word)}>Select original window on waveform</button>
      {variants.variants.map((v,i)=><div key={i}><p><strong>{v.phones.join(" · ")}</strong> · {v.status}</p>
        <div className="draft-tools">{v.intervals.map((p,j)=><button key={j} disabled={disabled} onClick={()=>onSelect(p)}
          aria-label={"Select hypothesis "+(i+1)+" phone "+(j+1)}>{p.phone} [{p.start}, {p.end})</button>)}</div></div>)}
      {!variants.variants.length&&<p>No compared alternatives for this window.</p>}
    </div>}
  </section>;
}
