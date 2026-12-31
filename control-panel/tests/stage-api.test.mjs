import {test} from "node:test";
import assert from "node:assert/strict";
import {authorize,validateRequest,readRequest} from "../lib/review-api.mjs";
const status={operation:"stage-status",item:"a".repeat(64),prepared_pin:"b".repeat(64),observation_pin:"c".repeat(64)};
const submit={...status,operation:"stage-submit",decision_pin:"d".repeat(64)};
const token="x".repeat(48),origin="http://127.0.0.1:3000";
function req(body,extra={}) {
  return new Request(origin+"/api/review",{method:"POST",headers:{host:"127.0.0.1:3000",origin,authorization:"Bearer "+token,"content-type":"application/json",...extra},body});
}
test("stage operations accept exact digests only",()=>{
  assert.deepEqual(validateRequest(status),status);
  assert.deepEqual(validateRequest(submit),submit);
  for(const bad of [{decision_pin:"x"},{decision_pin:"d".repeat(64)+"\n"},{stage_inputs:{}},{path:"/private"},{confirmed:true},{operation:"stage"}])
    assert.throws(()=>validateRequest({...submit,...bad}));
  const missing={...submit};delete missing.decision_pin;
  assert.throws(()=>validateRequest(missing));
});
test("stage request remains small and authenticated",async()=>{
  const env={GOBSHITE_PANEL_TOKEN:token,GOBSHITE_PANEL_ORIGIN:origin};
  assert.equal(authorize(req(JSON.stringify(submit)),env),200);
  assert.equal(authorize(req(JSON.stringify(submit),{origin:"https://example.invalid"}),env),403);
  assert.equal(authorize(req(JSON.stringify(submit),{authorization:"Bearer wrong"}),env),401);
  assert.deepEqual(await readRequest(req(JSON.stringify(submit))),submit);
  await assert.rejects(readRequest(req(JSON.stringify(submit)+" ".repeat(4096))));
});
