import test from "node:test";
import assert from "node:assert/strict";
import { validateRequest, invoke } from "../lib/review-api.mjs";
const pin="a".repeat(64);
const ref={schema:"gobshite.decte-independent-review.v1",package_sha256:pin,
  listening_evidence_sha256:"b".repeat(64),independent_of_asr:true,
  decision:"usable-for-further-review",words:[{start:100,end:200,text:"word"}]};
test("DECTE allows only exact bounded blind task requests",()=>{
  for(const operation of ["decte-audio","decte-detail"])
    assert.deepEqual(validateRequest({operation,package_sha256:pin}),{operation,package_sha256:pin});
  assert.deepEqual(validateRequest({operation:"decte-task"}),{operation:"decte-task"});
  assert.throws(()=>validateRequest({operation:"decte-task",path:"/private"}));
  assert.throws(()=>validateRequest({operation:"decte-audio",package_sha256:"bad"}));
});
test("DECTE submission binds independent words to the exact package",()=>{
  const request={operation:"decte-submit",package_sha256:pin,annotation:ref};
  assert.deepEqual(validateRequest(request),request);
  for(const annotation of [{...ref,package_sha256:"c".repeat(64)},{...ref,independent_of_asr:false},
    {...ref,words:[]},{...ref,words:[{start:2,end:1,text:"word"}]},{...ref,path:"/private"}])
    assert.throws(()=>validateRequest({...request,annotation}));
});
test("DECTE dispatch requires explicit host task and digest",async()=>{
  await assert.rejects(invoke({operation:"decte-task"},undefined,{GOBSHITE_PANEL_PYTHON:"/python"}),{status:503});
});

test("DECTE draft operations require exact task, revision and bounded string coordinates",()=>{
  const draft={schema:"gobshite.decte-panel-draft.v1",package_sha256:pin,decision:"",
    evidence:"",pending:false,words:[{text:"",start:"",end:""}]};
  const request={operation:"decte-draft-save",package_sha256:pin,expected_sha256:null,draft};
  assert.deepEqual(validateRequest({operation:"decte-draft-load",package_sha256:pin}),
    {operation:"decte-draft-load",package_sha256:pin});
  assert.deepEqual(validateRequest(request),request);
  assert.throws(()=>validateRequest({...request,expected_sha256:"not-a-pin"}));
  assert.throws(()=>validateRequest({...request,draft:{...draft,package_sha256:"b".repeat(64)}}));
  assert.throws(()=>validateRequest({...request,draft:{...draft,words:[{text:"x",start:1,end:2}]}}));
  assert.throws(()=>validateRequest({...request,draft:{...draft,source:"/private"}}));
});

test("DECTE queue listing is fixed and does not accept client-selected paths",()=>{
  assert.deepEqual(validateRequest({operation:"decte-queue"}),{operation:"decte-queue"});
  assert.deepEqual(validateRequest({operation:"decte-task",package_sha256:pin}),
    {operation:"decte-task",package_sha256:pin});
  assert.throws(()=>validateRequest({operation:"decte-queue",path:"/private/source.wav"}));
  assert.throws(()=>validateRequest({operation:"decte-task",path:"/private/source.wav"}));
});

test("post-listening quality endpoints are package-pinned and read-only",()=>{
  assert.deepEqual(validateRequest({operation:"decte-quality-queue"}),{operation:"decte-quality-queue"});
  assert.deepEqual(validateRequest({operation:"decte-quality-detail",package_sha256:pin}),
    {operation:"decte-quality-detail",package_sha256:pin});
  assert.throws(()=>validateRequest({operation:"decte-quality-detail",path:"/private/source.wav"}));
  assert.throws(()=>validateRequest({operation:"decte-quality-queue",package_sha256:pin}));
});
