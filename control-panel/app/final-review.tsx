import React from "react";
import {CHECKS,validReview} from "../lib/final-review.mjs";

export type Review={speaker:string;dialect:string;transcript:string;evidence:string;checks:Record<string,boolean>};
export type Decision="approved"|"rejected";
export type Reference={clip_id:string;decision:Decision;request_sha256:string};
export type Receipt=Reference & {review_sha256:string;reviewed_utc:string};
type Props={value:Review;original:string;audioLoaded:boolean;busy:boolean;recovery:Reference|null;
  onChange:(value:Review)=>void;onSubmit:(decision:Decision)=>void};
export function FinalReview({value,original,audioLoaded,busy,recovery,onChange,onSubmit}:Props){
  const change=(key:"speaker"|"dialect"|"transcript"|"evidence",text:string)=>{
    // Changing evidence or labels invalidates all explicit declarations.
    onChange({...value,[key]:text,checks:Object.fromEntries(Object.keys(CHECKS).map(k=>[k,false]))});
  };
  const count=Object.values(value.checks).filter(Boolean).length;
  return <section className="card final-review" aria-labelledby="final-review-heading">
    <p className="eyebrow">FINAL HUMAN DECISION</p><h2 id="final-review-heading">Final corpus review</h2>
    <p>Review the complete recording and underlying host evidence. Approval does not authorize export or training.</p>
    {recovery&&<p className="stage-warning">Re-enter the original values and checklist exactly to retry the same decision. The saved digest will be checked before sending.</p>}
    <div className="final-fields">
      <label>Pseudonymous speaker ID<input value={value.speaker} maxLength={128} disabled={busy} onChange={e=>change("speaker",e.target.value)}/></label>
      <label>Reviewed dialect<input value={value.dialect} maxLength={100} disabled={busy} onChange={e=>change("dialect",e.target.value)}/></label>
      <label>Final transcript<textarea rows={5} maxLength={16000} value={value.transcript} disabled={busy} onChange={e=>change("transcript",e.target.value)}/></label>
      {value.transcript!==original&&<p className="stage-warning">Corrected text differs from the staged transcript. Existing word and phone timing evidence does not verify the corrected text.</p>}
      <label>Private evidence reference<textarea rows={2} maxLength={2000} value={value.evidence} disabled={busy} onChange={e=>change("evidence",e.target.value)}/></label>
      <p className="muted">Enter a reference to your reviewed evidence (at least 20 characters), not raw consent documents or credentials.</p>
    </div>
    <fieldset disabled={busy}><legend>Explicit review checklist · {count}/8</legend>
      {Object.entries(CHECKS).map(([key,label])=><label className="final-check" key={key}>
        <input type="checkbox" checked={value.checks[key]} disabled={key==="whole_clip"&&!audioLoaded&&!recovery}
          onChange={e=>onChange({...value,checks:{...value.checks,[key]:e.target.checked}})}/><span>{label}</span>
      </label>)}
    </fieldset>
    {!audioLoaded&&!recovery&&<p className="muted">Load and listen to the verified audio before declaring whole-clip review.</p>}
    <div className="draft-tools">
      <button className="primary" disabled={busy||!validReview(value,"approved")||(!audioLoaded&&!recovery)||recovery?.decision==="rejected"} onClick={()=>onSubmit("approved")}>{recovery?"Retry original approval":"Approve clip"}</button>
      <button disabled={busy||!validReview(value,"rejected")||recovery?.decision==="approved"} onClick={()=>onSubmit("rejected")}>{recovery?"Retry original rejection":"Reject clip"}</button>
    </div>
    <p className="muted">Decisions are final. Approval requires every check. Rejection records the explicit checklist without requiring every check to pass.</p>
  </section>;
}
export function FinalReceipt({receipt}:{receipt:Receipt}){
 return <section className="card" aria-label="Final corpus decision receipt">
  <p className="eyebrow">RECORDED FINAL DECISION</p><h2>{receipt.decision==="approved"?"Clip approved":"Clip rejected"}</h2>
  <p>Recorded {receipt.reviewed_utc}. This receipt does not authorize export or training.</p>
  {([["Clip",receipt.clip_id],["Request",receipt.request_sha256],["Review",receipt.review_sha256]] as const).map(([name,digest])=>
    <div className="metric" key={name}><span>{name}</span><strong className="mono corpus-digest">{digest}</strong></div>)}
 </section>;
}
