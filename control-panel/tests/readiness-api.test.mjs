import {test} from "node:test";
import assert from "node:assert/strict";
import {authorize,validateRequest,readRequest} from "../lib/review-api.mjs";
const request={operation:"review-readiness",item:"a".repeat(64),prepared_pin:"b".repeat(64),observation_pin:"c".repeat(64)};
const token="x".repeat(48),origin="http://127.0.0.1:3000";
function req(body,extra={}) {
  return new Request(origin+"/api/review",{method:"POST",headers:{host:"127.0.0.1:3000",origin,authorization:"Bearer "+token,"content-type":"application/json",...extra},body});
}
test("readiness accepts only exact source pins",()=>{
  assert.deepEqual(validateRequest(request),request);
  for(const field of ["item","prepared_pin","observation_pin"]) {
    for(const value of [null,"x","a".repeat(64)+"\n"]) assert.throws(()=>validateRequest({...request,[field]:value}));
    const missing={...request};delete missing[field];assert.throws(()=>validateRequest(missing));
  }
  for(const extra of [{path:"/private"},{stage_inputs:{}},{confirmed:true},{operation:"stage"}]) assert.throws(()=>validateRequest({...request,...extra}));
});
test("readiness retains same-origin authorization and small body cap",async()=>{
  const env={GOBSHITE_PANEL_TOKEN:token,GOBSHITE_PANEL_ORIGIN:origin};
  assert.equal(authorize(req(JSON.stringify(request)),env),200);
  assert.equal(authorize(req(JSON.stringify(request),{origin:"https://example.invalid"}),env),403);
  assert.equal(authorize(req(JSON.stringify(request),{authorization:"Bearer wrong"}),env),401);
  assert.deepEqual(await readRequest(req(JSON.stringify(request))),request);
  await assert.rejects(readRequest(req(JSON.stringify(request)+" ".repeat(4096))));
});
