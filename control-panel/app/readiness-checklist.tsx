import React from "react";
import {BLOCKERS,EXTERNAL} from "../lib/readiness.mjs";

type Summary={sha256:string;revision:number;confirmed:boolean};
export type Readiness={transcript:Summary|null;acoustic:Summary|null;phonetic:Summary|null;
  word_span:[number,number]|null;word_count:number;word_span_frames:number;assessed_word_span_frames:number;
  clear_word_span_frames:number;acoustic_interval_count:number;acoustic_complete_count:number;
  phonetic_word_count:number;uncertain_word_count:number;phonetic_gap_frames:number;
  draft_blockers:(keyof typeof BLOCKERS)[];external_checks_not_performed:(keyof typeof EXTERNAL)[];
  draft_checks_clear:boolean};
type Props={report:Readiness|null;dirty:boolean;mismatch:boolean;disabled:boolean;error:boolean;onRefresh:()=>void;rate:number};
const percent=(n:number,d:number)=>d?((100*n/d).toFixed(1)+"%"):"Not assessed";
export default function ReadinessChecklist({report,dirty,mismatch,disabled,error,onRefresh,rate}:Props) {
  const current=report&&!dirty&&!mismatch&&!error;
  return <section className="card readiness" aria-labelledby="readiness-heading">
    <div className="section-head"><div><p className="eyebrow">CORPUS SUBMISSION / PREFLIGHT</p>
      <h2 id="readiness-heading">Review readiness</h2></div>
      <button disabled={disabled} onClick={onRefresh}>Refresh readiness</button></div>
    <p>Saved review diagnostics only. Submission is not authorized.</p>
    {error&&<p role="alert">Readiness unavailable. Refresh to check the current saved revisions.</p>}
    {dirty&&<p className="readiness-warning">Unsaved edits are not included in this snapshot. Save your changes and refresh.</p>}
    {mismatch&&<p className="readiness-warning">Saved revisions differ from the loaded editors. Restore the latest drafts before relying on the checklist.</p>}
    {!report&&!error&&<p className="muted">No readiness snapshot loaded.</p>}
    {report&&<>
      <p className="readiness-state" aria-live="polite">{!current?"Saved snapshot only — not current editor state":report.draft_checks_clear?"Saved draft checks clear — qualification still outstanding":"Saved draft checks outstanding"}</p>
      <div className="readiness-revisions">{(["transcript","acoustic","phonetic"] as const).map(key=>{
        const s=report[key];return <div key={key}><strong>{key}</strong><span>{s?"Revision "+s.revision+" · "+(s.confirmed?"Declared confirmed":"Unconfirmed"):"Not saved"}</span></div>;
      })}</div>
      <div className="readiness-coverage">
        <div><span>Assessed word span</span><strong>{percent(report.assessed_word_span_frames,report.word_span_frames)}</strong>
          <progress max={report.word_span_frames||1} value={report.assessed_word_span_frames}/></div>
        <div><span>Word span without declared defects or uncertainty</span><strong>{percent(report.clear_word_span_frames,report.word_span_frames)}</strong>
          <progress max={report.word_span_frames||1} value={report.clear_word_span_frames}/></div>
      </div>
      <p className="mono">{report.acoustic_complete_count}/{report.acoustic_interval_count} acoustic intervals assessed · {report.phonetic_word_count}/{report.word_count} words annotated or uncertain</p>
      <p className="mono">{report.uncertain_word_count} uncertain words · {(report.phonetic_gap_frames/rate).toFixed(3)} s uncovered inside annotated words</p>
      <h3>Outstanding draft checks ({report.draft_blockers.length})</h3>
      {report.draft_blockers.length?<ul>{report.draft_blockers.map(key=><li key={key}>{BLOCKERS[key]}</li>)}</ul>:<p>No outstanding checks in this saved draft snapshot.</p>}
    </>}
    <h3>Independent requirements — not checked here</h3>
    <ul className="readiness-external">{Object.entries(EXTERNAL).map(([key,label])=><li key={key}><span aria-hidden="true">○</span> {label}</li>)}</ul>
    <p className="muted">Acoustic coverage refers to the first-to-last reviewed word span, not the whole recording or eventual clip. Confirmation declarations are not independent qualification, consent or approval.</p>
  </section>;
}
