"use client";

import { useEffect, useRef, useState } from "react";
import DismissalControls, { reasons, receiptMatches, type Dismissal } from "./dismissal";
import NativeTrim from "./native-trim";
import TranscriptDraft, { type SavedDraft, type Word as DraftWord } from "./transcript-draft";
import { readDraftResponse } from "../lib/draft-storage.mjs";
import AcousticEditor, { type SavedAcoustic, type Interval } from "./acoustic-editor";
import { readAcousticResponse } from "../lib/acoustic-storage.mjs";
import { nativeWave } from "../lib/native-trim.mjs";
import PhoneticEditor, {PhoneHypotheses,type SavedPhones,type PhoneRow,type Hypotheses,type Variants,type HypothesisWindow} from "./phonetic-editor";
import {readPhoneticResponse,readHypotheses,readVariants} from "../lib/phonetic-storage.mjs";
import ReadinessChecklist, {type Readiness} from "./readiness-checklist";
import {readReadiness,revisionMismatch} from "../lib/readiness.mjs";
import SubmissionControls,{type StageTarget,type Recovery,type StageStatus,type StageReceipt} from "./submission-controls";
import {readTarget,readRecovery,targetOf,readStageStatus,readStageReceipt,canSubmit} from "../lib/stage-storage.mjs";
import PendingCorpus from "./pending-corpus";
import CorpusCoverage from "./corpus-coverage";
const RECOVERY_KEY="gobshite.pending-stage.v1";

type Position = { sample_rate: number; native_frames: [number, number]; start_ms_floor: number; end_ms_ceil: number;
  approximate_seek_url: string; local_presentation?: { status: string; crosses_discontinuity?: boolean } };
type Item = { id: string; video_id: string; prepared_sha256: string; observation_sha256: string; source_position: Position; priority: [boolean, number, boolean, number, number] };
type Page = { rows: Item[]; next_after: string | null; scanned: number; scan_truncated: boolean };
type Word = { start: number; end: number; text: string; confidence: number | null };
type Detail = { video_title: string; source_position: Position; sample_rate: number; channels: number; frames: number;
  waveform: [number, number][]; words: Word[]; asr_flags: string[];
  origin_claims: { claim_kind: string; place: string; basis: string; utterance_ms: [number, number]; question_ms: [number, number] | null }[];
  observation_sha256: string; quality_status: string; accent_status: string; accent_hypothesis: { dialect: string; speech_score: number; accent_score: number } | null };
const stamp = (ms: number) => {
  const n = Math.floor(ms / 1000);
  return String(Math.floor(n / 60)).padStart(2, "0") + ":" + String(n % 60).padStart(2, "0") + "." + String(ms % 1000).padStart(3, "0");
};
const duration = (p: Position) => ((p.native_frames[1] - p.native_frames[0]) / p.sample_rate).toFixed(1);
const tier = (n: number) => ["Origin / upbringing", "Birthplace", "Residence"][n] || "Unknown";
const describe = (d: Detail) => d.origin_claims.map(c => c.place).filter((p, i, all) => all.indexOf(p) === i).join(" · ") || "No origin claim";

export default function ReviewPanel() {
  const [token, setToken] = useState("");
  const [connected, setConnected] = useState(false);
  const [view,setView]=useState<"review"|"corpus"|"coverage">("review");
  const corpusView=useRef<PendingCorpus|null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [scanned, setScanned] = useState(0);
  const [selected, setSelected] = useState<Item | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [savedDraft, setSavedDraft] = useState<SavedDraft | null>(null);
  const [draftDirty, setDraftDirty] = useState(false);
  const [savedAcoustic, setSavedAcoustic] = useState<SavedAcoustic | null>(null);
  const [acousticDirty, setAcousticDirty] = useState(false);
  const [savedPhones,setSavedPhones]=useState<SavedPhones|null>(null);
  const [phonesLoaded,setPhonesLoaded]=useState(false);
  const [phoneDirty,setPhoneDirty]=useState(false);
  const [readiness,setReadiness]=useState<Readiness|null>(null);
  const [readinessError,setReadinessError]=useState(false);
  const [stageStatus,setStageStatus]=useState<StageStatus|null>(null);
  const [stageError,setStageError]=useState(false);
  const [pending,setPending]=useState<Recovery|null>(null);
  const [stageReceipt,setStageReceipt]=useState<StageReceipt|null>(null);
  const [phoneReset,setPhoneReset]=useState(0);
  const [hypotheses,setHypotheses]=useState<Hypotheses|null>(null);
  const [variants,setVariants]=useState<Variants|null>(null);
  const [transcriptReset, setTranscriptReset] = useState(0);
  const [acousticReset, setAcousticReset] = useState(0);
  const trim = useRef<NativeTrim>(null);
  const [url, setUrl] = useState("");
  const [nativeBytes, setNativeBytes] = useState<ArrayBuffer | null>(null);
  const [trimRange, setTrimRange] = useState<{start: number; end: number} | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [current, setCurrent] = useState(0);
  const [filter, setFilter] = useState("all");
  const [reason, setReason] = useState("");
  const [attempted, setAttempted] = useState(false);
  const [success, setSuccess] = useState("");
  const player = useRef<HTMLAudioElement>(null);
  const previewPlayer = useRef<HTMLAudioElement>(null);
  const request = useRef<AbortController | null>(null);
  const blob = useRef("");
  const inFlight = useRef(false);

  function clearPlayer() {
    player.current?.pause();
    previewPlayer.current?.pause();
    setNativeBytes(null);
    if (blob.current) URL.revokeObjectURL(blob.current);
    blob.current = "";
    setUrl("");
    setCurrent(0);
  }

  useEffect(()=>{
    try {
      const raw=sessionStorage.getItem(RECOVERY_KEY);
      if(raw)setPending(readRecovery(JSON.parse(raw)) as Recovery);
    } catch { setNotice("Local submission recovery reference could not be read."); }
  },[]);

  useEffect(() => () => {
    request.current?.abort();
    if (blob.current) URL.revokeObjectURL(blob.current);
  }, []);

  useEffect(() => {
    if (!draftDirty && !acousticDirty && !phoneDirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [draftDirty, acousticDirty, phoneDirty]);

  function leaveDraft() {
    return (!draftDirty && !acousticDirty && !phoneDirty) || window.confirm("Discard unsaved transcript, acoustic or phonetic changes? Saved revisions are retained.");
  }

  function resetPhones() {setSavedPhones(null);setPhoneDirty(false);setPhonesLoaded(false);setPhoneReset(n=>n+1);}
  function resetDraft() { setReadiness(null);setReadinessError(false);setSavedDraft(null); setDraftDirty(false); setSavedAcoustic(null); setAcousticDirty(false); resetPhones();setHypotheses(null);setVariants(null); }

  function resetStage() {setStageStatus(null);setStageError(false);setStageReceipt(null);}
  function stageTarget(item:Item):StageTarget {
    return readTarget({item:item.id,prepared_pin:item.prepared_sha256,observation_pin:item.observation_sha256}) as StageTarget;
  }
  function completeStage(target:StageTarget,receipt:StageReceipt) {
    // A matching terminal receipt is the only automatic removal of recovery state.
    try {sessionStorage.removeItem(RECOVERY_KEY);} catch { /* receipt already verified */ }
    setPending(null);clearPlayer();resetDraft();resetStage();setStageReceipt(receipt);
    setItems(previous=>previous.filter(item=>item.id!==target.item));
    setSelected(null);setDetail(null);setTrimRange(null);setReason("");setAttempted(false);
    setSuccess(receipt.corpus_ids.length+" clip(s) staged for final corpus review. No training or approval authorized.");
  }
  function forgetRecovery() {
    if(inFlight.current||!pending||!window.confirm("Clear only this tab's recovery reference? This does not cancel or reverse a server submission. Retain a copy of the reference if reconciliation is still needed."))return;
    try {sessionStorage.removeItem(RECOVERY_KEY);} catch {setNotice("Local recovery reference could not be cleared.");return;}
    setPending(null);clearPlayer();resetDraft();resetStage();setSelected(null);setDetail(null);setTrimRange(null);
  }

  function draftBinding(item: Item, value: Detail) {
    return {item_id:item.id, prepared_sha256:item.prepared_sha256, observation_sha256:value.observation_sha256,
      frames:value.frames, source_start:value.source_position.native_frames[0]};
  }

  async function api(payload: object, signal: AbortSignal) {
    const res = await fetch("/api/review", {
      method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
      body: JSON.stringify(payload), cache: "no-store", signal, credentials: "omit"
    });
    if (!res.ok) throw Error(res.status === 401 ? "Access token rejected." :
      res.status === 429 ? "The backend is busy. Retry shortly." : "Review evidence is unavailable or has changed.");
    return res;
  }

  async function refreshStage(target:StageTarget,signal:AbortSignal,expected:string|null=null) {
    setStageStatus(null);setStageError(false);
    try {
      const response=await api({operation:"stage-status",...target},signal);
      const status=readStageStatus(await response.json(),target,expected) as StageStatus;
      if(signal.aborted)return null;
      setStageStatus(status);
      return status;
    } catch {
      if(!signal.aborted)setStageError(true);
      return null;
    }
  }
  function checkStage() {
    if(inFlight.current||attempted||(!pending&&!selected))return;
    const target=pending?targetOf(pending) as StageTarget:stageTarget(selected!);
    void operation(async signal=>{
      const status=await refreshStage(target,signal,pending?.decision_pin??null);
      if(status?.state==="staged"&&status.receipt&&(pending||(!draftDirty&&!acousticDirty&&!phoneDirty)))
        completeStage(target,status.receipt);
    });
  }
  function submitStage() {
    if(inFlight.current||attempted||(!pending&&!selected)||!stageStatus?.decision_sha256)return;
    const dirty=draftDirty||acousticDirty||phoneDirty;
    const mismatch=revisionMismatch(readiness,savedDraft,savedAcoustic,savedPhones,phonesLoaded);
    const ready=!!readiness?.draft_checks_clear&&!readinessError;
    if(!canSubmit(stageStatus,{dirty,mismatch,ready,recovering:!!pending,busy:false}))return;
    const target=pending?targetOf(pending) as StageTarget:stageTarget(selected!);
    const ref=readRecovery({...target,decision_pin:stageStatus.decision_sha256}) as Recovery;
    if(pending&&pending.decision_pin!==ref.decision_pin)return;
    if(!window.confirm("Submit this exact saved decision to the pending corpus? Independent qualification and active grants will be rechecked. This is not final approval or training."))return;
    try { sessionStorage.setItem(RECOVERY_KEY,JSON.stringify(ref)); }
    catch {setNotice("Cannot preserve a recovery reference in this tab. Submission was not attempted.");return;}
    setPending(ref);clearPlayer();resetDraft();setDetail(null);setTrimRange(null);setStageStatus(null);setStageError(false);
    void operation(async signal=>{
      try {
        const response=await api({operation:"stage-submit",...ref},signal);
        const receipt=readStageReceipt(await response.json(),ref) as StageReceipt;
        if(!signal.aborted)completeStage(target,receipt);
      } catch {
        if(!signal.aborted)setStageError(true);
        throw Error("Submission not confirmed. Check its status; retry only the same decision.");
      }
    });
  }
  async function refreshReadiness(item:Item,value:Detail,signal:AbortSignal) {
    setReadiness(null);setReadinessError(false);
    try {
      const binding=draftBinding(item,value);
      const response=await api({operation:"review-readiness",item:binding.item_id,
        prepared_pin:binding.prepared_sha256,observation_pin:binding.observation_sha256},signal);
      const snapshot=readReadiness(await response.json(),binding) as Readiness;
      if(!signal.aborted)setReadiness(snapshot);
    } catch {
      if(!signal.aborted)setReadinessError(true);
    }
    if(!signal.aborted)await refreshStage(stageTarget(item),signal);
  }
  function checkReadiness() {
    if(!selected||!detail||attempted||inFlight.current)return;
    void operation(signal=>refreshReadiness(selected,detail,signal));
  }

  async function operation(run: (signal: AbortSignal) => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    const controller = new AbortController();
    request.current = controller;
    setBusy(true); setNotice(""); setSuccess("");
    try { await run(controller.signal); }
    catch (e) { if (!controller.signal.aborted) setNotice(e instanceof Error ? e.message : "Review unavailable."); }
    finally { if (request.current === controller) { request.current = null; inFlight.current = false; setBusy(false); } }
  }

  function list(after: string | null) {
    if (inFlight.current || (connected&&pending) || !leaveDraft()) return;
    void operation(async signal => {
      const res = await api({ operation: "list", after }, signal);
      const page = await res.json() as Page;
      if (signal.aborted) return;
      clearPlayer(); resetDraft(); resetStage(); setSelected(null); setDetail(null); setTrimRange(null); setReason(""); setAttempted(false);
      setConnected(true); setItems(page.rows); setNext(page.next_after); setScanned(page.scanned);
    });
  }

  function open(item: Item) {
    if (inFlight.current || attempted || pending || !leaveDraft()) return;
    clearPlayer(); resetDraft(); resetStage(); setSelected(item); setDetail(null); setTrimRange(null); setReason(""); setAttempted(false);
    void operation(async signal => {
      const target=stageTarget(item);
      const staged=await refreshStage(target,signal);
      if(signal.aborted)return;
      if(staged?.state==="staged"&&staged.receipt){completeStage(target,staged.receipt);return;}
      if(staged&&["retry","reserved-unavailable","reserved-other","disposed-other"].includes(staged.state))return;
      const res = await api({ operation: "detail", item: item.id, prepared_pin: item.prepared_sha256 }, signal);
      const value = await res.json() as Detail;
      if (signal.aborted) return;
      if(value.observation_sha256!==target.observation_pin)throw Error("Candidate observation changed.");
      const saved = await api({operation:"draft-load",item:item.id,prepared_pin:item.prepared_sha256,
        observation_pin:value.observation_sha256}, signal);
      const restored = readDraftResponse(await saved.json(), draftBinding(item,value)) as SavedDraft | null;
      if (signal.aborted) return;
      const acoustic = await api({operation:"acoustic-load",item:item.id,prepared_pin:item.prepared_sha256,
        observation_pin:value.observation_sha256}, signal);
      const restoredAcoustic = readAcousticResponse(await acoustic.json(),draftBinding(item,value)) as SavedAcoustic | null;
      if (!signal.aborted) { setSavedDraft(restored); setSavedAcoustic(restoredAcoustic); setDetail(value); await refreshReadiness(item,value,signal); }
    });
  }

  function saveDraft(rows: DraftWord[], confirmed: boolean) {
    if (!selected || !detail || attempted || inFlight.current) return;
    if (phoneDirty && !window.confirm("Saving a new transcript revision invalidates phonetic work for the previous revision. Discard unsaved phonetic changes if the save succeeds?")) return;
    const binding = draftBinding(selected, detail);
    const previousRevision = savedDraft?.record.revision ?? 0;
    setReadiness(null);setReadinessError(false);
    void operation(async signal => {
      try {
        const response = await api({operation:"draft-save",item:binding.item_id,prepared_pin:binding.prepared_sha256,
          observation_pin:binding.observation_sha256,rows,confirmed,expected_sha256:savedDraft?.draft_sha256 ?? null},signal);
        const receipt = readDraftResponse(await response.json(), binding, {rows,confirmed,previousRevision}) as SavedDraft;
        if (!signal.aborted) { if(receipt.draft_sha256!==savedDraft?.draft_sha256)resetPhones(); setSavedDraft(receipt); setDraftDirty(false); await refreshReadiness(selected,detail,signal); }
      } catch {
        throw Error("Draft save not confirmed. Your edits are still here. Retry unchanged or restore the latest saved draft.");
      }
    });
  }

  function saveAcoustic(intervals: Interval[], confirmed: boolean) {
    if (!selected || !detail || attempted || inFlight.current) return;
    const binding = draftBinding(selected,detail);
    const previousRevision = savedAcoustic?.record.revision ?? 0;
    setReadiness(null);setReadinessError(false);
    void operation(async signal => {
      try {
        const response = await api({operation:"acoustic-save",item:binding.item_id,prepared_pin:binding.prepared_sha256,
          observation_pin:binding.observation_sha256,intervals,confirmed,expected_sha256:savedAcoustic?.draft_sha256 ?? null},signal);
        const receipt = readAcousticResponse(await response.json(),binding,{intervals,confirmed,previousRevision}) as SavedAcoustic;
        if (!signal.aborted) { setSavedAcoustic(receipt); setAcousticDirty(false); await refreshReadiness(selected,detail,signal); }
      } catch {
        throw Error("Acoustic save not confirmed. Your edits are still here. Retry unchanged or restore the latest acoustic draft.");
      }
    });
  }

  function restoreDraft(kind: "transcript" | "acoustic") {
    if (!selected || !detail || attempted || inFlight.current) return;
    const dirty = kind==="transcript" ? draftDirty : acousticDirty;
    if(kind==="transcript" && phoneDirty && !window.confirm("If the saved transcript revision has changed, unsaved phonetic changes will be discarded. Continue?")) return;
    if (dirty && !window.confirm("Discard unsaved "+kind+" changes? The other draft is retained.")) return;
    const binding = draftBinding(selected,detail);
    setReadiness(null);setReadinessError(false);
    void operation(async signal => {
      const response = await api({operation:kind==="transcript"?"draft-load":"acoustic-load",
        item:binding.item_id,prepared_pin:binding.prepared_sha256,observation_pin:binding.observation_sha256},signal);
      const body = await response.json();
      if (signal.aborted) return;
      if (kind==="transcript") {
        const restored=readDraftResponse(body,binding) as SavedDraft|null;
        if(restored?.draft_sha256!==savedDraft?.draft_sha256)resetPhones();
        setSavedDraft(restored);
        setDraftDirty(false); setTranscriptReset(n=>n+1);
      } else {
        setSavedAcoustic(readAcousticResponse(body,binding) as SavedAcoustic | null);
        setAcousticDirty(false); setAcousticReset(n=>n+1);
      }
      await refreshReadiness(selected,detail,signal);
    });
  }

  function loadPhones() {
    if(!selected||!detail||!savedDraft?.record.human_confirmation_declared||attempted||inFlight.current)return;
    if(phoneDirty&&!window.confirm("Discard unsaved phonetic changes? Other drafts are retained."))return;
    const binding=draftBinding(selected,detail),transcript=savedDraft;
    setReadiness(null);setReadinessError(false);
    void operation(async signal=>{
      const response=await api({operation:"phonetic-load",item:binding.item_id,prepared_pin:binding.prepared_sha256,
        observation_pin:binding.observation_sha256,transcript_pin:transcript.draft_sha256},signal);
      const restored=readPhoneticResponse(await response.json(),binding,transcript) as SavedPhones|null;
      if(!signal.aborted){setSavedPhones(restored);setPhoneDirty(false);setPhoneReset(n=>n+1);setPhonesLoaded(true);await refreshReadiness(selected,detail,signal);}
    });
  }
  function savePhones(rows:PhoneRow[],confirmed:boolean) {
    if(!selected||!detail||!savedDraft?.record.human_confirmation_declared||!phonesLoaded||attempted||inFlight.current)return;
    const binding=draftBinding(selected,detail),transcript=savedDraft;
    const previousRevision=savedPhones?.record.revision??0;
    setReadiness(null);setReadinessError(false);
    void operation(async signal=>{
      try {
        const response=await api({operation:"phonetic-save",item:binding.item_id,prepared_pin:binding.prepared_sha256,
          observation_pin:binding.observation_sha256,transcript_pin:transcript.draft_sha256,rows,confirmed,
          expected_sha256:savedPhones?.draft_sha256??null},signal);
        const receipt=readPhoneticResponse(await response.json(),binding,transcript,{rows,confirmed,previousRevision}) as SavedPhones;
        if(!signal.aborted){setSavedPhones(receipt);setPhoneDirty(false);await refreshReadiness(selected,detail,signal);}
      } catch {
        throw Error("Phonetic save not confirmed. Edits retained; retry unchanged or restore the latest draft.");
      }
    });
  }
  function loadHypotheses(word:HypothesisWindow|null=null) {
    if(!selected||!detail||attempted||inFlight.current)return;
    const binding=draftBinding(selected,detail);
    void operation(async signal=>{
      const response=await api({operation:"phone-hypotheses",item:binding.item_id,prepared_pin:binding.prepared_sha256,
        observation_pin:binding.observation_sha256,word_index:word?.word_index??null},signal);
      const body=await response.json();
      if(signal.aborted)return;
      if(word)setVariants(readVariants(body,word,binding.frames) as Variants);
      else {setHypotheses(readHypotheses(body,binding.frames) as Hypotheses);setVariants(null);}
    });
  }
  function selectPhoneRange(range:{start:number;end:number}) {trim.current?.selectForReview({start:range.start,end:range.end});}

  function listen() {
    if (!selected || !detail) return;
    void operation(async signal => {
      const res = await api({ operation: "audio", item: selected.id, prepared_pin: selected.prepared_sha256 }, signal);
      const file = await res.blob();
      if (file.size > 8 * 1024 ** 2) throw Error("Native audio exceeds preview limit.");
      const bytes = await file.arrayBuffer();
      if (signal.aborted) return;
      nativeWave(bytes, detail.sample_rate, detail.channels, detail.frames);
      clearPlayer();
      blob.current = URL.createObjectURL(file);
      setNativeBytes(bytes);
      setUrl(blob.current);
    });
  }

  function dismiss() {
    if (!selected || !detail || inFlight.current || !reasons.some(([key]) => key === reason) || !leaveDraft()) return;
    const decision: Dismissal = { operation: "dismiss", item: selected.id,
      prepared_pin: selected.prepared_sha256, observation_pin: detail.observation_sha256, reason };
    setAttempted(true);setReadiness(null);setReadinessError(false);
    player.current?.pause();
    previewPlayer.current?.pause();
    void operation(async signal => {
      const res = await api(decision, signal);
      const receipt: unknown = await res.json();
      if (signal.aborted) return;
      if (!receiptMatches(receipt, decision)) throw Error("Dismissal receipt could not be verified. Retry the same decision.");
      clearPlayer();
      setItems(previous => previous.filter(item => item.id !== decision.item));
      resetDraft(); setSelected(null); setDetail(null); setTrimRange(null); setReason(""); setAttempted(false);
      setSuccess("Candidate dismissed. Original recording retained.");
    });
  }

  function changeView(nextView:"review"|"corpus"|"coverage") {
    if(view===nextView||inFlight.current||attempted||pending||!leaveDraft()||(view==="corpus"&&!corpusView.current?.canLeave()))return;
    clearPlayer();resetDraft();resetStage();setSelected(null);setDetail(null);setTrimRange(null);setReason("");setNotice("");setSuccess("");setView(nextView);
  }

  function disconnect() {
    if (!leaveDraft()||(view==="corpus"&&!corpusView.current?.canLeave())) return;
    resetDraft();resetStage();
    request.current?.abort(); request.current = null; inFlight.current = false;
    clearPlayer(); setBusy(false); setConnected(false);setView("review"); setToken(""); setItems([]); setSelected(null);
    setDetail(null); setTrimRange(null); setNext(null); setNotice(""); setScanned(0);
    setReason(""); setAttempted(false); setSuccess("");
  }

  const dirty=draftDirty||acousticDirty||phoneDirty;
  const mismatch=revisionMismatch(readiness,savedDraft,savedAcoustic,savedPhones,phonesLoaded);
  const submission=<SubmissionControls status={stageStatus} pending={pending} busy={busy||attempted} dirty={dirty} mismatch={mismatch}
    ready={!!readiness?.draft_checks_clear&&!readinessError} error={stageError} onRefresh={checkStage} onSubmit={submitStage} onForget={forgetRecovery}/>;
  const visible = items.filter(item => filter === "all" || String(item.priority[1]) === filter);
  return <main className="shell">
    <header className="topbar"><div className="brand"><span className="brand-mark">G</span><div><strong>GOBSHITE</strong><small>Research control panel</small></div></div>
      <div className="top-actions"><span className="pill"><i />{connected ? "Local session" : "Locked"}</span>
        {connected && <button className="quiet" onClick={disconnect}>Disconnect</button>}</div>
    </header>
    <div className="heading"><div><p className="eyebrow">SPEECH CORPUS / REVIEW</p><h1>{view==="coverage"?"Corpus coverage":view==="corpus"?"Pending corpus":"Speech review"}</h1><p>{view==="coverage"?"Explore indexed regional coverage and research corpus diversity.":view==="corpus"?"Inspect staged recordings before final corpus review.":"Listen, inspect provenance and verify regional evidence."}</p></div><span className="mode">{view==="coverage"?"Read-only coverage snapshot":view==="corpus"?"Final human corpus review":"Human review · pending corpus submission"}</span></div>
    {connected&&<nav className="corpus-nav" aria-label="Review workspace"><button aria-pressed={view==="review"} disabled={busy||attempted||!!pending} onClick={()=>changeView("review")}>Recording review</button><button aria-pressed={view==="corpus"} disabled={busy||attempted||!!pending} onClick={()=>changeView("corpus")}>Pending corpus</button><button aria-pressed={view==="coverage"} disabled={busy||attempted||!!pending} onClick={()=>changeView("coverage")}>Coverage dashboard</button></nav>}
    {!connected ? <section className="login card">
      <p className="eyebrow">PRIVATE OPERATOR ACCESS</p><h2>Connect to Gobshite</h2><p><a href="/ivie">Open independent IViE timing review</a> · <a href="/decte">Review DECTE listening task</a> · <a href="/licensed-review">Review licensed speech excerpts</a></p><p>Use the access token configured on the local panel host. It is held only in this browser tab's memory.</p>
      <form onSubmit={e => { e.preventDefault(); list(null); }}>
        <label htmlFor="token">Access token</label><input id="token" type="password" autoComplete="off" value={token} onChange={e => setToken(e.target.value)} required minLength={32} maxLength={256} />
        <button className="primary" disabled={busy || token.length < 32}>{busy ? "Connecting…" : "Unlock review queue"}</button>
      </form>
    </section> : view==="coverage" ? <CorpusCoverage api={api}/> : view==="corpus" ? <PendingCorpus api={api} ref={corpusView}/> : <div className="workspace">
      <aside className="card queue"><div className="section-head"><div><p className="eyebrow">PREPARED CANDIDATES</p><h2>Review queue</h2></div><button className="quiet" onClick={() => list(null)} disabled={busy || attempted || !!pending}>Refresh</button></div>
        <label htmlFor="evidence-filter" className="sr">Evidence filter</label><select id="evidence-filter" value={filter} onChange={e => setFilter(e.target.value)}><option value="all">All evidence tiers</option><option value="0">Origin / upbringing</option><option value="1">Birthplace</option><option value="2">Residence</option></select>
        <div className="queue-meta">{items.length} ready in this page · {scanned} scanned</div>
        <div className="queue-list">{visible.map(item => <button key={item.id} className={"candidate " + (selected?.id === item.id ? "active" : "")} onClick={() => open(item)} disabled={busy || attempted || !!pending}>
          <span className="candidate-top"><strong>{tier(item.priority[1])}</strong><span>{duration(item.source_position)}s</span></span>
          <span className="mono">{item.video_id} · {stamp(item.source_position.start_ms_floor)}</span>
          <small>{item.priority[0] ? "Multiple strongest locations" : "Origin evidence pending review"}</small>
        </button>)}</div>
        {!visible.length && <p className="empty">No matching ready candidates in this page.</p>}
        <div className="queue-foot"><button disabled={busy || attempted || !!pending} onClick={() => list(null)}>First page</button><button disabled={busy || attempted || !!pending || next === null} onClick={() => list(next)}>Next page →</button></div>
      </aside>
      <section className="inspector">
        {pending||(!detail&&selected) ? submission : !detail ? <div className="card placeholder"><p className="eyebrow">CANDIDATE INSPECTOR</p><h2>{busy ? "Verifying evidence…" : "Select a candidate"}</h2><p>Native waveform, source timestamps and model evidence will appear here. No recording is loaded until requested.</p></div> :
          <>
            <section className="card recording">
              <div className="section-head"><div><p className="eyebrow">SOURCE RECORDING</p><h2>{detail.video_title}</h2><p className="mono">{stamp(detail.source_position.start_ms_floor)} – {stamp(detail.source_position.end_ms_ceil)} · {duration(detail.source_position)} seconds</p></div>
              <a href={detail.source_position.approximate_seek_url} target="_blank" rel="noreferrer noopener">Open YouTube ↗</a></div>
              <div className="chips"><span>{detail.sample_rate.toLocaleString()} Hz native</span><span>{detail.channels === 1 ? "Mono" : "Stereo"}</span><span>{detail.source_position.local_presentation?.status === "verified-local" ? "Local PTS mapped" : "Decoded clock"}</span></div>
              <NativeTrim ref={trim} key={selected?.prepared_sha256} frames={detail.frames} rate={detail.sample_rate}
                channels={detail.channels} sourceStart={detail.source_position.native_frames[0]}
                waveform={detail.waveform} current={current} bytes={nativeBytes}
                disabled={busy || attempted} previewRef={previewPlayer} pauseOriginal={()=>player.current?.pause()} onRangeChange={setTrimRange} />
              {url ? <audio ref={player} src={url} controls preload="metadata" aria-label="Full candidate audio" onPlay={()=>previewPlayer.current?.pause()} onTimeUpdate={e => setCurrent(e.currentTarget.currentTime)} /> :
                <button className="primary" onClick={listen} disabled={busy || attempted}>{busy ? "Verifying audio…" : "Load private audio"}</button>}
              <p className="muted">YouTube seek is approximate. Original video player alignment is not verified.</p>
            </section>
            <div className="evidence-grid">
              <section className="card"><p className="eyebrow">ASR HYPOTHESIS</p><h2>Transcript</h2><div className="transcript">{detail.words.map((w, i) => <button className={current * detail.sample_rate + detail.source_position.native_frames[0] >= w.start && current * detail.sample_rate + detail.source_position.native_frames[0] < w.end ? "word playing" : "word"} key={i} title={w.confidence === null ? "Confidence unknown" : "Model confidence " + w.confidence.toFixed(2)} disabled={!url || busy || attempted} onClick={() => { previewPlayer.current?.pause(); if (player.current) player.current.currentTime = (w.start - detail.source_position.native_frames[0]) / detail.sample_rate; }}>{w.text}</button>)}</div>
              {!detail.words.length && <p className="muted">No usable word timings.</p>}<p className="muted">Original model hypothesis, not independently reviewed alignment. {detail.asr_flags.length ? "ASR flags: " + detail.asr_flags.join(", ") : ""}</p></section>
              <section className="card"><p className="eyebrow">REGIONAL CONTEXT</p><h2>{describe(detail)}</h2>
                {detail.origin_claims.map((c, i) => <div className="claim" key={i}><strong>{c.place}</strong><small>{c.claim_kind.replace("self-reported-", "")} · {stamp(c.utterance_ms[0])}</small></div>)}
                <div className="metric"><span>Quality evidence</span><strong>{detail.quality_status}</strong></div><div className="metric"><span>Accent hypothesis</span><strong>{detail.accent_hypothesis?.dialect || detail.accent_status}</strong></div>
                {detail.accent_hypothesis && <div className="metric"><span>Model score (uncalibrated)</span><strong>{detail.accent_hypothesis.accent_score.toFixed(3)}</strong></div>}
                <p className="muted">Origin claims are contextual evidence, not verified accent labels.</p>
              </section>
            </div>
            <TranscriptDraft key={"transcript:"+(selected?.prepared_sha256 ?? "")+":"+transcriptReset} hypothesis={detail.words} frames={detail.frames}
              sourceStart={detail.source_position.native_frames[0]} range={trimRange}
              disabled={busy || attempted} audioLoaded={nativeBytes !== null} observationPin={detail.observation_sha256}
              saved={savedDraft} onDirtyChange={setDraftDirty} onSave={saveDraft} onRestore={()=>restoreDraft("transcript")} />
            <AcousticEditor key={"acoustic:"+(selected?.prepared_sha256 ?? "")+":"+acousticReset} frames={detail.frames} rate={detail.sample_rate}
              sourceStart={detail.source_position.native_frames[0]} range={trimRange} disabled={busy || attempted}
              audioLoaded={nativeBytes !== null} saved={savedAcoustic} onDirtyChange={setAcousticDirty}
              onSave={saveAcoustic} onRestore={()=>restoreDraft("acoustic")} onSelect={range=>trim.current?.selectForReview(range)} />
            <PhoneHypotheses list={hypotheses} variants={variants} disabled={busy||attempted}
              onLoad={()=>loadHypotheses()} onInspect={loadHypotheses} onSelect={selectPhoneRange}/>
            {savedDraft?.record.human_confirmation_declared && phonesLoaded ?
              <PhoneticEditor key={"phonetic:"+savedDraft.draft_sha256+":"+phoneReset} transcript={savedDraft} saved={savedPhones}
                range={trimRange} disabled={busy||attempted} audioLoaded={nativeBytes!==null}
                onSelect={selectPhoneRange} onSave={savePhones} onRestore={loadPhones} onDirty={setPhoneDirty}/> :
              <section className="card"><h2>Phonetic annotation</h2>
                <p>Save a human-confirmed transcript before annotating its pronunciation.</p>
                <button disabled={busy||attempted||!savedDraft?.record.human_confirmation_declared} onClick={loadPhones}>Load phonetic draft</button>
              </section>}
            <ReadinessChecklist report={readiness} rate={detail.sample_rate} dirty={draftDirty||acousticDirty||phoneDirty}
              mismatch={revisionMismatch(readiness,savedDraft,savedAcoustic,savedPhones,phonesLoaded)}
              disabled={busy||attempted} error={readinessError} onRefresh={checkReadiness}/>
            {submission}
            <DismissalControls reason={reason} busy={busy} attempted={attempted} onReason={setReason}
              onDismiss={dismiss} onRefresh={() => list(null)} />
          </>}
      </section>
    </div>}
    {notice && <div role="alert" className="notice">{notice}</div>}
    {success && <div role="status" className="success">{success}</div>}
    {connected&&stageReceipt&&<section className="card stage-receipt" aria-label="Pending corpus receipt"><h2>Pending corpus receipt</h2>
      <p className="mono">{stageReceipt.recorded_utc}</p><ul>{stageReceipt.corpus_ids.map(id=><li className="mono" key={id}>{id}</li>)}</ul></section>}
    <footer>Private local review · No training or corpus approval from this screen.</footer>
  </main>;
}
