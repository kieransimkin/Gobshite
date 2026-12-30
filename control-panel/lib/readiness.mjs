const exact=(v,keys)=>!!v&&typeof v==="object"&&!Array.isArray(v)&&Object.keys(v).sort().join(",")===keys;
const pin=v=>typeof v==="string"&&v.length===64&&/^[0-9a-f]{64}$/.test(v);
const integer=(v,min,max)=>Number.isSafeInteger(v)&&v>=min&&v<=max;
export const EXTERNAL={
 "independent-alignment-and-speaker-turns":"Independent alignment and speaker turns",
 "calibrated-quality-and-bandwidth":"Calibrated quality and bandwidth",
 "detector-coverage-and-vetoes":"Detector coverage and vetoes",
 "held-out-pipeline-qualification":"Held-out pipeline qualification",
 "source-group-independence":"Source-group independence",
 "active-corpus-grant-and-consent":"Active corpus grant and consent",
 "host-staging-inputs":"Host staging inputs"
};
export const BLOCKERS={
 "transcript-unconfirmed":"Save a confirmed transcript",
 "acoustic-unconfirmed":"Save confirmed acoustic observations",
 "word-span-acoustic-coverage-incomplete":"Complete acoustic assessment of the reviewed word span",
 "word-span-acoustic-defect-or-uncertainty":"Resolve acoustic defects or uncertainty",
 "phonetic-unconfirmed":"Save phonetic confirmation for the current transcript",
 "phonetic-uncertainty":"Resolve uncertain pronunciations",
 "phonetic-coverage-gaps":"Inspect uncovered frames inside annotated words"
};
const summary=v=>v===null||(exact(v,"confirmed,revision,sha256")&&pin(v.sha256)&&integer(v.revision,1,Number.MAX_SAFE_INTEGER)&&typeof v.confirmed==="boolean");

export function readReadiness(r,binding) {
  if(!exact(r,"acoustic,acoustic_complete_count,acoustic_interval_count,assessed_word_span_frames,binding,clear_word_span_frames,draft_blockers,draft_checks_clear,external_checks_not_performed,phonetic,phonetic_gap_frames,phonetic_word_count,schema,submission_authorized,training_authorized,transcript,uncertain_word_count,word_count,word_span,word_span_frames")||
    r.schema!=="gobshite.youtube-review-readiness.v1"||r.submission_authorized!==false||r.training_authorized!==false||
    !exact(r.binding,"frames,item_id,observation_sha256,prepared_sha256,source_start")||
    !exact(binding,"frames,item_id,observation_sha256,prepared_sha256,source_start")||
    !Object.keys(binding).every(k=>r.binding[k]===binding[k])||
    ![binding.item_id,binding.observation_sha256,binding.prepared_sha256].every(pin)||
    !integer(binding.frames,1,Number.MAX_SAFE_INTEGER)||!integer(binding.source_start,0,Number.MAX_SAFE_INTEGER-binding.frames)||
    ![r.transcript,r.acoustic,r.phonetic].every(summary)||
    !integer(r.word_count,0,300)||!integer(r.acoustic_interval_count,0,12)||
    !integer(r.acoustic_complete_count,0,r.acoustic_interval_count)||
    !integer(r.word_span_frames,0,binding.frames)||
    !integer(r.assessed_word_span_frames,0,r.word_span_frames)||
    !integer(r.clear_word_span_frames,0,r.assessed_word_span_frames)||
    !integer(r.phonetic_word_count,0,r.word_count)||
    !integer(r.uncertain_word_count,0,r.phonetic_word_count)||
    !integer(r.phonetic_gap_frames,0,r.word_span_frames)||
    !Array.isArray(r.external_checks_not_performed)||
    JSON.stringify(r.external_checks_not_performed)!==JSON.stringify(Object.keys(EXTERNAL)))
    throw Error("Invalid review readiness snapshot");
  const confirmed=r.transcript?.confirmed===true;
  if(confirmed ? (!Array.isArray(r.word_span)||r.word_span.length!==2||
      !integer(r.word_span[0],0,binding.frames-1)||!integer(r.word_span[1],r.word_span[0]+1,binding.frames)||
      r.word_span[1]-r.word_span[0]!==r.word_span_frames||r.word_count<1) :
      (r.word_span!==null||r.word_count!==0||r.word_span_frames!==0||r.phonetic!==null))
    throw Error("Invalid reviewed word span");
  if((r.acoustic===null&&(r.acoustic_interval_count||r.assessed_word_span_frames))||
      (r.acoustic?.confirmed&&(r.acoustic_interval_count===0||r.acoustic_complete_count!==r.acoustic_interval_count))||
      (r.phonetic===null&&(r.phonetic_word_count||r.phonetic_gap_frames))||
      (r.phonetic?.confirmed&&r.phonetic_word_count!==r.word_count))
    throw Error("Inconsistent review counts");
  const expected=[];
  if(!confirmed)expected.push("transcript-unconfirmed");
  if(!r.acoustic?.confirmed)expected.push("acoustic-unconfirmed");
  if(r.word_span&&r.assessed_word_span_frames<r.word_span_frames)expected.push("word-span-acoustic-coverage-incomplete");
  if(r.assessed_word_span_frames>r.clear_word_span_frames)expected.push("word-span-acoustic-defect-or-uncertainty");
  if(!r.phonetic?.confirmed)expected.push("phonetic-unconfirmed");
  if(r.uncertain_word_count)expected.push("phonetic-uncertainty");
  if(r.phonetic_gap_frames)expected.push("phonetic-coverage-gaps");
  if(!Array.isArray(r.draft_blockers)||JSON.stringify(r.draft_blockers)!==JSON.stringify(expected)||
     r.draft_checks_clear!==(expected.length===0))throw Error("Inconsistent review blockers");
  return r;
}

export function revisionMismatch(report,transcript,acoustic,phonetic,phonesLoaded) {
  if(!report)return false;
  const same=(summary,draft)=>(summary?.sha256??null)===(draft?.draft_sha256??null)&&
    (summary?.revision??null)===(draft?.record.revision??null)&&
    (summary?.confirmed??null)===(draft?.record.human_confirmation_declared??null);
  return !same(report.transcript,transcript)||!same(report.acoustic,acoustic)||
    (phonesLoaded&&!same(report.phonetic,phonetic));
}
