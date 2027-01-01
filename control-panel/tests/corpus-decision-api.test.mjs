import {test} from "node:test";
import assert from "node:assert/strict";
import {authorize,validateRequest,readRequest} from "../lib/review-api.mjs";
const status={operation:"corpus-review-status",clip_id:"a".repeat(64)};
const checks=Object.fromEntries(["audio_quality","context","privacy","speaker_attribution","split_independence","synthesis_rights","transcript","whole_clip"].map(k=>[k,true]));
const decision={...status,operation:"corpus-review",decision:"approved",speaker:"speaker-fixture",dialect:"North West English",
  transcript:"hello",checks,evidence:"Synthetic private evidence reference"};
const token="x".repeat(48),origin="http://127.0.0.1:3000";
const req=(body,extra={})=>new Request(origin+"/api/review",{method:"POST",headers:{host:"127.0.0.1:3000",
  origin,authorization:"Bearer "+token,"content-type":"application/json",...extra},body});
test("exact final review shape and complete boolean checklist",()=>{
  assert.deepEqual(validateRequest(status),status);
  assert.deepEqual(validateRequest(decision),decision);
  assert.deepEqual(validateRequest({...decision,decision:"rejected",checks:{...checks,privacy:false}}).decision,"rejected");
  for(const bad of [{clip_id:"a".repeat(64)+"\n"},{speaker:"invalid speaker"},{dialect:""},{evidence:"short"},
    {checks:{...checks,privacy:false}},{checks:{...checks,privacy:1}},{checks:{}},{decision:"pending"},{path:"private"},
    {transcript:"a".repeat(16001)},{training_authorized:true}])
    assert.throws(()=>validateRequest({...decision,...bad}));
});
test("final review body bound and authorization",async()=>{
  const env={GOBSHITE_PANEL_TOKEN:token,GOBSHITE_PANEL_ORIGIN:origin};
  assert.equal(authorize(req(JSON.stringify(decision)),env),200);
  assert.equal(authorize(req(JSON.stringify(decision),{origin:"https://example.invalid"}),env),403);
  assert.equal(authorize(req(JSON.stringify(decision),{authorization:"Bearer wrong"}),env),401);
  const long={...decision,transcript:"a".repeat(5000)};
  assert.deepEqual(await readRequest(req(JSON.stringify(long))),long);
  await assert.rejects(readRequest(req(JSON.stringify(status)+" ".repeat(4096))));
  await assert.rejects(readRequest(req(JSON.stringify(decision)+" ".repeat(256*1024))));
});
