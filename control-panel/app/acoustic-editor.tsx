import React from "react";
import { OPTIONS, MAX_INTERVALS, addInterval, validIntervals, sameAcoustic } from "../lib/acoustic-storage.mjs";

type Range = { start: number; end: number };
type Field = keyof typeof OPTIONS;
export type Interval = Range & Record<Field, string | null>;
export type SavedAcoustic = { draft_sha256: string; record: { revision: number; intervals: Interval[]; human_confirmation_declared: boolean } };
type Props = { frames: number; rate: number; sourceStart: number; range: Range | null; disabled: boolean; audioLoaded: boolean;
  saved: SavedAcoustic | null; onDirtyChange: (dirty: boolean) => void;
  onSave: (rows: Interval[], confirmed: boolean) => void; onRestore: () => void; onSelect: (range: Range) => void };
type State = { rows: Interval[]; confirmed: boolean };
const labels: Record<Field,string> = {background:"Background noise",overlap:"Speaker overlap",music:"Music",clipping:"Audible clipping",clarity:"Speech clarity"};

export default class AcousticEditor extends React.Component<Props, State> {
  state: State = {rows:this.props.saved?.record.intervals ?? [],confirmed:this.props.saved?.record.human_confirmation_declared ?? false};

  componentDidUpdate(previous: Props, state: State) {
    const wasDirty = !sameAcoustic(state.rows,state.confirmed,previous.saved);
    const dirty = !sameAcoustic(this.state.rows,this.state.confirmed,this.props.saved);
    if (wasDirty!==dirty) this.props.onDirtyChange(dirty);
  }

  private replace(rows: Interval[]) { this.setState({rows,confirmed:false}); }
  private edit(index: number, field: Field, value: string | null) {
    this.setState(s=>({rows:s.rows.map((row,i)=>i===index?{...row,[field]:value}:row),confirmed:false}));
  }

  render() {
    const { frames, rate, sourceStart, range, disabled, audioLoaded, saved, onSave, onRestore, onSelect } = this.props;
    const { rows, confirmed } = this.state;
    const dirty = !sameAcoustic(rows,confirmed,saved);
    const canConfirm = validIntervals(rows,true,frames);
    const canSave = validIntervals(rows,confirmed,frames);
    const next = addInterval(rows,range,frames) as Interval[] | null;
    const whole = addInterval(rows,{start:0,end:frames},frames) as Interval[] | null;
    const covered = rows.reduce((total,row)=>total+row.end-row.start,0);
    const assessed = rows.filter(row=>Object.keys(OPTIONS).every(k=>row[k as Field]!==null)).length;
    return <section className="card acoustic-editor" aria-labelledby="acoustic-heading">
      <p className="eyebrow">INDEPENDENT LISTENING OBSERVATIONS</p>
      <h2 id="acoustic-heading">Acoustic quality assessment</h2>
      <p>Select and listen to a region in the waveform above, then add it here. Use uncertain when a defect cannot be judged. Nothing is pre-classified.</p>
      <div className="draft-tools">
        <button disabled={disabled || !next} onClick={()=>{if(next)this.replace(next);}}>Add waveform interval</button>
        <button disabled={disabled || !whole} onClick={()=>{if(whole)this.replace(whole);}}>Assess whole candidate</button>
      </div>
      <p className="mono">{rows.length}/{MAX_INTERVALS} intervals · {assessed} fully assessed · {(covered/frames*100).toFixed(1)}% selected coverage</p>
      <p className="muted">{range ? "Current waveform range ["+range.start+", "+range.end+")" : "No explicit waveform range selected."}
        {range && !next ? " · Range overlaps an interval or exceeds the limit." : ""}</p>
      {rows.map((row,i)=><fieldset className="acoustic-interval" key={row.start+"-"+row.end}>
        <legend>Interval {i+1} · {((row.end-row.start)/rate).toFixed(3)} s</legend>
        <p className="mono">Source frames [{sourceStart+row.start}, {sourceStart+row.end})</p>
        <div className="draft-tools">
          <button disabled={disabled} onClick={()=>onSelect({start:row.start,end:row.end})}>Select interval {i+1} on waveform</button>
          <button disabled={disabled} onClick={()=>this.replace(rows.filter((_,j)=>i!==j))}>Remove interval {i+1}</button>
        </div>
        <div className="acoustic-fields">{(Object.keys(OPTIONS) as Field[]).map(field=><label key={field}>{labels[field]} {i+1}
          <select aria-label={labels[field]+" "+(i+1)} value={row[field]??""} disabled={disabled} onChange={e=>this.edit(i,field,e.target.value||null)}>
            <option value="">Not assessed</option>
            {OPTIONS[field].map(option=><option value={option} key={option}>{option.replaceAll("-"," ")}</option>)}
          </select></label>)}</div>
      </fieldset>)}
      <label className="draft-confirm"><input type="checkbox" checked={confirmed} disabled={disabled || !canConfirm || (!audioLoaded && !confirmed)}
        onChange={e=>this.setState({confirmed:e.target.checked})}/>I listened to and assessed every field in these intervals.</label>
      <p className="muted">Confirmation describes the listed intervals only, not the full recording. Subjective listening does not establish measured bandwidth, numerical quality, or corpus eligibility. Detector vetoes remain in force.</p>
      <div className="draft-save">
        <p aria-live="polite" className="mono">{dirty?"Unsaved acoustic changes":saved?"Saved acoustic revision "+saved.record.revision:"No saved acoustic draft"}</p>
        <div className="draft-tools">
          <button className="primary" disabled={disabled || !dirty || !canSave} onClick={()=>onSave(rows,confirmed)}>Save acoustic draft</button>
          <button disabled={disabled} onClick={onRestore}>Restore latest acoustic draft</button>
        </div>
      </div>
    </section>;
  }
}
