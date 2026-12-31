import React from "react";
import {canSubmit} from "../lib/stage-storage.mjs";
export type StageTarget={item:string;prepared_pin:string;observation_pin:string};
export type Recovery=StageTarget & {decision_pin:string};
export type StageReceipt={corpus_ids:string[];recorded_utc:string};
export type StageStatus={state:string;decision_sha256:string|null;receipt:StageReceipt|null;training_authorized:false};
type Props={status:StageStatus|null;pending:Recovery|null;busy:boolean;dirty:boolean;mismatch:boolean;ready:boolean;error:boolean;
  onRefresh:()=>void;onSubmit:()=>void;onForget:()=>void};
const messages:Record<string,string>={
  "not-provisioned":"No host-provisioned decision for this candidate.",
  "drafts-changed":"Saved drafts or independent review evidence changed or are unavailable. Ask the host operator to recheck the decision.",
  "provisioned":"Host decision provisioned. Independent qualification and active rights will be checked during submission.",
  "retry":"Interrupted submission reserved. Only the identical decision may be retried.",
  "reserved-unavailable":"Reserved submission evidence is unavailable. Ask the host operator to resolve it; do not replace the decision.",
  "reserved-other":"A different decision is reserved. Resolve it on the host.",
  "disposed-other":"A different disposition already exists. Do not submit again.",
  "staged":"Submission recorded in the pending corpus registry."
};
export default function SubmissionControls({status,pending,busy,dirty,mismatch,ready,error,onRefresh,onSubmit,onForget}:Props) {
  const recovery=!!pending;
  const eligible=canSubmit(status,{dirty,mismatch,ready,recovering:recovery,busy});
  return <section className="card stage-controls" aria-labelledby="stage-heading">
    <p className="eyebrow">PENDING CORPUS / SUBMISSION</p><h2 id="stage-heading">Submit reviewed recording</h2>
    <p>Stage an explicitly provisioned decision for final corpus review. This does not approve a clip, authorize export or start training.</p>
    {pending&&<p className="stage-warning">Submission outcome unresolved. The original decision is locked in this tab until a verified receipt is received or the local recovery reference is explicitly cleared.</p>}
    {error&&<p className="stage-warning">Submission status unavailable or changed. Refresh before retrying.</p>}
    <p aria-live="polite">{status?messages[status.state]:"No verified submission status loaded."}</p>
    {status?.decision_sha256&&<p className="mono">Decision {status.decision_sha256.slice(0,16)}…</p>}
    {pending&&<details><summary>Recovery reference</summary><pre className="mono stage-reference">{JSON.stringify(pending)}</pre></details>}
    {dirty&&<p className="stage-warning">Save or restore unsaved annotations first.</p>}
    {mismatch&&<p className="stage-warning">Restore current saved revisions before submitting.</p>}
    {!recovery&&status?.state==="provisioned"&&!ready&&<p className="muted">A current clear saved-draft checklist is required before the first submission.</p>}
    <div className="draft-tools">
      <button disabled={busy} onClick={onRefresh}>Check submission status</button>
      <button className="primary" disabled={!eligible} onClick={onSubmit}>{recovery||status?.state==="retry"?"Retry same submission":"Submit to pending corpus"}</button>
      {pending&&<button disabled={busy} onClick={onForget}>Clear local recovery reference</button>}
    </div>
    <p className="muted">The host rechecks exact saved revisions, source evidence, independent qualification and active grants. No private qualification paths are supplied by the browser.</p>
  </section>;
}
