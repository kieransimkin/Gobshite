import {test} from "node:test";
import assert from "node:assert/strict";
import {readTarget,readRecovery,targetOf,readStageStatus,readStageReceipt,canSubmit} from "../lib/stage-storage.mjs";
const target={item:"a".repeat(64),prepared_pin:"b".repeat(64),observation_pin:"c".repeat(64)};
const ref={...target,decision_pin:"d".repeat(64)};
const receipt={schema:"gobshite.youtube-review-disposition.v1",item_id:target.item,prepared_sha256:target.prepared_pin,
  request:{action:"stage",evidence_sha256:target.observation_pin,inputs_sha256:"e".repeat(64),reason:null},
  outcome:"staged",corpus_ids:["f".repeat(64)],recorded_utc:"2026-12-31T00:00:00+00:00",training_authorized:false};
const status={state:"provisioned",decision_sha256:ref.decision_pin,receipt:null,training_authorized:false};
const terminal={...status,state:"staged",receipt};
const result={decision_sha256:ref.decision_pin,receipt,training_authorized:false};
const flags={dirty:false,mismatch:false,ready:true,recovering:false,busy:false};

test("strict digest-only recovery reference",()=>{
  assert.deepEqual(readTarget(target),target);assert.deepEqual(readRecovery(ref),ref);assert.deepEqual(targetOf(ref),target);
  for(const change of [{decision_pin:"d".repeat(64)+"\n"},{item:"x"},{token:"secret"},{prepared_pin:null}])
    assert.throws(()=>readRecovery({...ref,...change}));
});
test("stage status and recovery identity",()=>{
  assert.equal(readStageStatus(status,target),status);
  assert.equal(readStageStatus(terminal,target,ref.decision_pin),terminal);
  const missing={...status,state:"not-provisioned",decision_sha256:null};
  assert.equal(readStageStatus(missing,target),missing);
  assert.throws(()=>readStageStatus(missing,target,ref.decision_pin));
  assert.throws(()=>readStageStatus({...status,decision_sha256:"1".repeat(64)},target,ref.decision_pin));
  for(const change of [{state:"other"},{receipt},{training_authorized:true},{decision_sha256:null},{path:"private"}])
    assert.throws(()=>readStageStatus({...status,...change},target));
});
test("pending-only receipt matches exact request and corpus identities",()=>{
  assert.deepEqual(readStageReceipt(result,ref),receipt);
  for(const change of [{item_id:"1".repeat(64)},{prepared_sha256:"1".repeat(64)},{outcome:"dismissed"},
    {training_authorized:true},{corpus_ids:[]},{corpus_ids:[...receipt.corpus_ids,...receipt.corpus_ids]},
    {recorded_utc:"not-a-date"},{request:{...receipt.request,evidence_sha256:"1".repeat(64)}},
    {request:{...receipt.request,action:"dismiss"}},{request:{...receipt.request,inputs_sha256:null}}])
    assert.throws(()=>readStageReceipt({...result,receipt:{...receipt,...change}},ref));
  assert.throws(()=>readStageReceipt({...result,decision_sha256:"1".repeat(64)},ref));
  assert.throws(()=>readStageReceipt({...result,training_authorized:true},ref));
  assert.throws(()=>readStageStatus({...terminal,receipt:null},target));
});
test("first submission requires current saved checklist",()=>{
  assert.equal(canSubmit(status,flags),true);
  for(const change of [{dirty:true},{mismatch:true},{ready:false},{busy:true}])
    assert.equal(canSubmit(status,{...flags,...change}),false);
  for(const state of ["drafts-changed","reserved-unavailable","reserved-other","disposed-other","staged"])
    assert.equal(canSubmit({...status,state},flags),false);
});
test("exact retry or recovery does not require reopening draft media",()=>{
  assert.equal(canSubmit({...status,state:"retry"},{...flags,ready:false}),true);
  assert.equal(canSubmit(status,{...flags,ready:false,recovering:true}),true);
  assert.equal(canSubmit(status,{...flags,ready:false,recovering:true,dirty:true}),false);
  assert.equal(canSubmit(null,flags),false);
});
