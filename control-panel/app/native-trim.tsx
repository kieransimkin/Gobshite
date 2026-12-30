import React from "react";
import { dragRange, frameAt, parseRange, sliceNativeWave } from "../lib/native-trim.mjs";

type Range = { start: number; end: number };
type Props = { frames: number; rate: number; channels: number; sourceStart: number;
  waveform: [number, number][]; current: number; bytes: ArrayBuffer | null; disabled: boolean;
  previewRef: React.RefObject<HTMLAudioElement | null>; pauseOriginal: () => void;
  onRangeChange: (range: Range | null) => void };
type State = { selection: Range; start: string; end: string; preview: string; error: string };

export default class NativeTrim extends React.Component<Props, State> {
  state: State = { selection: { start: 0, end: this.props.frames }, start: "0",
    end: String(this.props.frames), preview: "", error: "" };
  private previewUrl = "";
  private drag: { id: number; anchor: number; previous: Range } | null = null;

  componentDidUpdate(previous: Props) {
    if ((!previous.disabled && this.props.disabled) || previous.bytes !== this.props.bytes) {
      this.clearPreview();
      if (this.state.preview || this.state.error) this.setState({ preview: "", error: "" });
    }
  }

  componentWillUnmount() { this.clearPreview(); }

  private clearPreview() {
    const audio = this.props.previewRef.current;
    if (audio) { audio.pause(); audio.removeAttribute("src"); audio.load(); }
    if (this.previewUrl) URL.revokeObjectURL(this.previewUrl);
    this.previewUrl = "";
  }

  selectForReview(range: Range) {
    if (this.props.disabled || !parseRange(String(range.start),String(range.end),this.props.frames)) return;
    this.select(range);
  }

  private select(range: Range) {
    this.clearPreview();
    this.setState({ selection: range, start: String(range.start), end: String(range.end), preview: "", error: "" });
    this.props.onRangeChange(range);
  }

  private changeDraft(field: "start" | "end", value: string) {
    this.clearPreview();
    this.setState(state => ({ ...state, [field]: value, preview: "", error: "" }),
      () => this.props.onRangeChange(parseRange(this.state.start, this.state.end, this.props.frames)));
  }

  private position(event: React.PointerEvent<SVGSVGElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    return frameAt((event.clientX - rect.left) / rect.width, this.props.frames);
  }

  private preview() {
    const { bytes, rate, channels, frames, disabled, pauseOriginal, previewRef } = this.props;
    const range = parseRange(this.state.start, this.state.end, frames);
    if (disabled || !bytes || !range || !previewRef.current) return;
    try {
      this.clearPreview();
      const clip = sliceNativeWave(bytes, rate, channels, frames, range.start, range.end);
      this.previewUrl = URL.createObjectURL(new Blob([clip], { type: "audio/wav" }));
      pauseOriginal();
      const audio = previewRef.current;
      audio.src = this.previewUrl;
      const url = this.previewUrl;
      this.setState({ selection: range, preview: url, error: "" });
      // Playback is invoked from the explicit user gesture. The separate WAV
      // contains only the selected frames even if a browser seeks imprecisely.
      void audio.play().catch(() => {
        if (this.previewUrl === url) this.setState({ error: "Press play on the selection player to listen." });
      });
    } catch {
      this.clearPreview();
      this.setState({ preview: "", error: "Native selection could not be prepared." });
    }
  }

  render() {
    const { frames, rate, sourceStart, waveform, current, bytes, disabled, previewRef, pauseOriginal } = this.props;
    const { selection, start, end, preview, error } = this.state;
    const draft = parseRange(start, end, frames);
    const shown = draft || selection;
    const x = (frame: number) => frame / frames * 768;
    return <div className="native-trim">
      <svg className="waveform trim-waveform" viewBox="0 0 768 120" preserveAspectRatio="none"
        role="img" aria-label="Native PCM waveform envelope; drag to select a range"
        onPointerDown={e => {
          if (disabled || this.drag || e.button !== 0) return;
          const anchor = this.position(e);
          this.drag = { id: e.pointerId, anchor, previous: shown };
          e.currentTarget.setPointerCapture(e.pointerId);
          this.select(dragRange(anchor, anchor, frames));
        }}
        onPointerMove={e => {
          if (!disabled && this.drag?.id === e.pointerId) this.select(dragRange(this.drag.anchor, this.position(e), frames));
        }}
        onPointerUp={e => {
          if (this.drag?.id !== e.pointerId) return;
          const drag = this.drag; this.drag = null;
          this.select(disabled ? drag.previous : dragRange(drag.anchor, this.position(e), frames));
        }}
        onPointerCancel={e => {
          if (this.drag?.id !== e.pointerId) return;
          const previous = this.drag.previous; this.drag = null; this.select(previous);
        }}
        onLostPointerCapture={e => {
          if (this.drag?.id !== e.pointerId) return;
          const previous = this.drag.previous; this.drag = null; this.select(previous);
        }}>
        <rect x={x(shown.start)} y="0" width={x(shown.end-shown.start)} height="120" fill="#397b67" opacity=".38"/>
        <line x1="0" y1="60" x2="768" y2="60" stroke="#49605e" strokeDasharray="3 5"/>
        {waveform.map(([lo, hi], i) => <line key={i} x1={(i + .5) * 768 / waveform.length} x2={(i + .5) * 768 / waveform.length}
          y1={60 - hi * 54} y2={60 - lo * 54} stroke="#57d3b4" strokeWidth="1.8"/>)}
        {[shown.start, shown.end].map((frame, i) => <line key={i} x1={x(frame)} x2={x(frame)} y1="0" y2="120" stroke="#e0f3e9" strokeWidth="2"/>)}
        <line x1={x(Math.min(frames, current * rate))} x2={x(Math.min(frames, current * rate))} y1="0" y2="120" stroke="#f4c36a" strokeWidth="2"/>
      </svg>
      <div className="axis"><span>0.000 s</span><span>Native candidate clock</span><span>{(frames/rate).toFixed(3)} s</span></div>
      <div className="trim-controls">
        <p className="eyebrow">NON-DESTRUCTIVE TRIM PREVIEW</p>
        <p>Drag the waveform or enter exact candidate-relative sample frames. End is exclusive.</p>
        <div className="trim-fields">
          <label>Start frame<input type="text" inputMode="numeric" value={start} onChange={e=>this.changeDraft("start",e.target.value)} disabled={disabled} maxLength={12}/></label>
          <label>End frame (exclusive)<input type="text" inputMode="numeric" value={end} onChange={e=>this.changeDraft("end",e.target.value)} disabled={disabled} maxLength={12}/></label>
        </div>
        {draft ? <p className="mono" aria-live="polite">Source frames [{sourceStart+draft.start}, {sourceStart+draft.end}) · {draft.end-draft.start} frames · {((draft.end-draft.start)/rate).toFixed(6)} s</p>
          : <p role="alert">Enter integer frames with 0 ≤ start &lt; end ≤ {frames}.</p>}
        <div className="trim-actions">
          <button onClick={()=>this.select({start:0,end:frames})} disabled={disabled}>Reset selection</button>
          <button className="primary" onClick={()=>this.preview()} disabled={disabled || !bytes || !draft}>Play selection</button>
        </div>
        {!bytes && <p className="muted">Load private audio below to enable selection playback.</p>}
        <audio ref={previewRef} controls hidden={!preview} aria-label="Selection audio preview" onPlay={pauseOriginal}/>
        {error && <p role="alert">{error}</p>}
        <p className="muted">Preview only. Not saved, not a reviewed alignment, and not a corpus edit. The full recording remains unchanged.</p>
      </div>
    </div>;
  }
}
