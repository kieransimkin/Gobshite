import React from "react";
import { assessRows, textOnly, MAX_WORDS, MAX_WORD_LENGTH } from "../lib/transcript-draft.mjs";

import { draftRowsValid, sameDraft } from "../lib/draft-storage.mjs";

type Range = { start: number; end: number };
export type Word = { text: string; start: string; end: string };
export type SavedDraft = { draft_sha256: string; record: { revision: number; rows: Word[]; human_confirmation_declared: boolean } };
type Props = { hypothesis: { text: string }[]; frames: number; sourceStart: number;
  range: Range | null; disabled: boolean; audioLoaded: boolean; observationPin: string; saved: SavedDraft | null;
  onDirtyChange: (dirty: boolean) => void; onSave: (rows: Word[], confirmed: boolean) => void; onRestore: () => void };
type State = { rows: Word[]; confirmed: boolean; message: string };

const blank = (): Word => ({ text: "", start: "", end: "" });

export default class TranscriptDraft extends React.Component<Props, State> {
  state: State = { rows: this.props.saved?.record.rows ?? [blank()],
    confirmed: this.props.saved?.record.human_confirmation_declared ?? false, message: "" };

  componentDidUpdate(previous: Props, state: State) {
    const wasDirty = !sameDraft(state.rows, state.confirmed, previous.saved);
    const dirty = !sameDraft(this.state.rows, this.state.confirmed, this.props.saved);
    if (wasDirty !== dirty) this.props.onDirtyChange(dirty);
  }

  private replace(rows: Word[]) { this.setState({ rows, confirmed: false, message: "" }); }
  private edit(index: number, fields: Partial<Word>) {
    this.setState(s => ({ rows: s.rows.map((row, i) => i === index ? { ...row, ...fields } : row),
      confirmed: false, message: "" }));
  }
  render() {
    const { hypothesis, frames, sourceStart, range, disabled, audioLoaded, observationPin, saved, onSave, onRestore } = this.props;
    const { rows, confirmed, message } = this.state;
    const assessed = assessRows(rows, frames, sourceStart);
    const dirty = !sameDraft(rows, confirmed, saved);
    const canSave = draftRowsValid(rows) && (!confirmed || !!assessed.words);
    const empty = rows.length === 1 && Object.values(rows[0]).every(v => v === "");
    return <section className="card transcript-draft" aria-labelledby="draft-heading">
      <p className="eyebrow">INDEPENDENT HUMAN ANNOTATION</p>
      <h2 id="draft-heading">Corrected transcript &amp; word alignment</h2>
      <p>Correct the words against the recording. Enter candidate-relative native frames, or select a word in the waveform and apply that range. Model timings are never copied.</p>
      <div className="draft-tools">
        <button disabled={disabled || !empty || !hypothesis.length} onClick={() => {
          try { const words = textOnly(hypothesis); if(words.length) this.replace(words); }
          catch { this.setState({ message: "Hypothesis exceeds draft limits." }); }
        }}>Copy ASR text only</button>
        <button disabled={disabled || rows.length >= MAX_WORDS} onClick={() => this.replace([...rows, blank()])}>Add word</button>
        <button disabled={disabled || empty} onClick={() => this.replace([blank()])}>Clear draft</button>
      </div>
      <p className="mono">Observation {observationPin.slice(0, 12)}… · {rows.length}/{MAX_WORDS} words</p>
      <p className="muted">{range ? "Waveform range [" + range.start + ", " + range.end + ")" : "No valid waveform range selected."} End frames are exclusive.</p>
      <div className="draft-rows">
        {rows.map((row, i) => <div className="draft-row" key={i}>
          <span className="draft-index">{i+1}</span>
          <label>Word {i+1}<input value={row.text} maxLength={MAX_WORD_LENGTH} disabled={disabled}
            onChange={e => this.edit(i, { text: e.target.value })}/></label>
          <label>Start {i+1}<input inputMode="numeric" value={row.start} maxLength={12} disabled={disabled}
            onChange={e => this.edit(i, { start: e.target.value })}/></label>
          <label>End {i+1}<input inputMode="numeric" value={row.end} maxLength={12} disabled={disabled}
            onChange={e => this.edit(i, { end: e.target.value })}/></label>
          <div className="draft-row-actions">
            <button aria-label={"Apply waveform range to word " + (i+1)} disabled={disabled || !range}
              onClick={() => { if(range) this.edit(i, {start:String(range.start),end:String(range.end)}); }}>Use range</button>
            <button aria-label={"Remove word " + (i+1)} disabled={disabled}
              onClick={() => this.replace(rows.length === 1 ? [blank()] : rows.filter((_, j) => j !== i))}>Remove</button>
          </div>
          {assessed.errors[i] && <small className="draft-error">{assessed.errors[i]}</small>}
        </div>)}
      </div>
      {message && <p role="alert">{message}</p>}
      {assessed.words && <p className="mono">Valid draft · source frames [{assessed.words[0].start}, {assessed.words[assessed.words.length-1].end})</p>}
      <label className="draft-confirm"><input type="checkbox" checked={confirmed} disabled={disabled || (!confirmed && !audioLoaded) || !assessed.words}
        onChange={e => this.setState({ confirmed: e.target.checked })}/>
        I listened to the recording and independently checked each word and boundary.</label>
      <p className="muted">{confirmed ? "Human confirmation declared." : "Draft not independently confirmed."} A saved declaration is not proof of review, approval or training admission.</p>
      <div className="draft-save">
        <p aria-live="polite" className="mono">{dirty ? "Unsaved changes" : saved ? "Saved revision " + saved.record.revision : "No saved draft"}</p>
        {saved && dirty && <p className="muted">Last verified save: revision {saved.record.revision}. Your changes are not yet stored.</p>}
        {!canSave && <p className="muted">Use valid text and integer or blank frame fields before saving.</p>}
        <div className="draft-tools">
          <button className="primary" disabled={disabled || !dirty || !canSave} onClick={() => onSave(rows, confirmed)}>Save draft</button>
          <button disabled={disabled} onClick={onRestore}>Restore latest saved draft</button>
        </div>
        <p className="muted">Drafts are stored privately on the Gobshite host. If a save is interrupted, retry it unchanged or restore the latest revision. Restoring discards unsaved changes only after confirmation.</p>
      </div>
    </section>;
  }
}
