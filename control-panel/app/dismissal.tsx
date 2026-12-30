import React from "react";

export const reasons = [
  ["not-useful", "Not useful for the corpus"],
  ["speaker-uncertain", "Speaker uncertain"],
  ["quality", "Insufficient audio quality"],
  ["rights", "Rights or consent concern"],
  ["duplicate", "Duplicate recording"],
  ["other", "Other"]
] as const;

export type Dismissal = { operation: "dismiss"; item: string; prepared_pin: string; observation_pin: string; reason: string };

export function receiptMatches(value: unknown, request: Dismissal): boolean {
  if (!value || typeof value !== "object") return false;
  const r = value as { schema?: unknown; item_id?: unknown; prepared_sha256?: unknown; outcome?: unknown;
    training_authorized?: unknown; corpus_ids?: unknown; request?: { action?: unknown; evidence_sha256?: unknown;
      inputs_sha256?: unknown; reason?: unknown } };
  return r.schema === "gobshite.youtube-review-disposition.v1" && r.item_id === request.item &&
    r.prepared_sha256 === request.prepared_pin && r.outcome === "dismissed" &&
    r.training_authorized === false && Array.isArray(r.corpus_ids) && r.corpus_ids.length === 0 &&
    r.request?.action === "dismiss" && r.request.evidence_sha256 === request.observation_pin &&
    r.request.inputs_sha256 === null && r.request.reason === request.reason;
}

type Props = { reason: string; busy: boolean; attempted: boolean;
  onReason: (reason: string) => void; onDismiss: () => void; onRefresh: () => void };

export default function DismissalControls({ reason, busy, attempted, onReason, onDismiss, onRefresh }: Props) {
  const valid = reasons.some(([key]) => key === reason);
  return <section className="card dismissal" aria-labelledby="dismiss-heading">
    <p className="eyebrow">HUMAN REVIEW DECISION</p>
    <h2 id="dismiss-heading">Dismiss candidate</h2>
    <p>Remove this candidate from the ready queue. The decision is permanent; original recordings and evidence are retained. No corpus admission or training is authorized.</p>
    <div className="dismiss-form">
      <label htmlFor="dismiss-reason">Dismissal reason</label>
      <select id="dismiss-reason" value={reason} onChange={e => onReason(e.target.value)} disabled={busy || attempted}>
        <option value="">Choose a reason…</option>
        {reasons.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select>
      <div className="dismiss-actions">
        <button className="danger" disabled={busy || !valid} onClick={onDismiss}>
          {busy && attempted ? "Recording decision…" : attempted ? "Retry same dismissal" : "Confirm dismissal"}
        </button>
        {attempted && !busy && <button className="quiet" onClick={onRefresh}>Refresh queue instead</button>}
      </div>
    </div>
    {attempted && !busy && <p className="muted">The outcome is unconfirmed. Retry with the same reason, or refresh the queue to check whether the decision was recorded.</p>}
  </section>;
}
