import {test} from "node:test";
import assert from "node:assert/strict";
import {authorize, validateRequest, readRequest} from "../lib/review-api.mjs";
const load={operation:"acoustic-load",item:"a".repeat(64),prepared_pin:"b".repeat(64),observation_pin:"c".repeat(64)};
const row={start:0,end:24000,background:"clean",overlap:"absent",music:"absent",clipping:"not-audible",clarity:"clear"};
const save={...load,operation:"acoustic-save",intervals:[row],confirmed:true,expected_sha256:null};
const token="x".repeat(48), origin="http://127.0.0.1:3000";
function req(body,extra={}) {
  return new Request(origin+"/api/review",{method:"POST",headers:{host:"127.0.0.1:3000",origin,authorization:"Bearer "+token,"content-type":"application/json",...extra},body});
}
test("valid acoustic load, save and incomplete draft",()=>{
  assert.deepEqual(validateRequest(load),load);
  assert.deepEqual(validateRequest(save),save);
  const partial={...save,confirmed:false,intervals:[{...row,clarity:null}]};
  assert.deepEqual(validateRequest(partial),partial);
});
test("strict request fields, bounds and categorical observations",()=>{
  for(const bad of [{path:"/private"},{confirmed:1},{expected_sha256:"d".repeat(64)+"\n"},{intervals:[]},
    {intervals:[{...row,end:0}]},{intervals:[{...row,start:0.5}]},{intervals:[row,row]},
    {intervals:[{...row,clarity:null}]},{intervals:[{...row,clipping:false}]},
    {intervals:[{...row,bandwidth_hz:24000}]},{intervals:Array(13).fill(row)}])
    assert.throws(()=>validateRequest({...save,...bad}));
});
test("uncertainty and touching intervals remain valid",()=>{
  const request={...save,intervals:[row,{...row,start:24000,end:48000,overlap:"uncertain"}]};
  assert.deepEqual(validateRequest(request),request);
});
test("body cap and same-origin bearer checks",async()=>{
  const env={GOBSHITE_PANEL_TOKEN:token,GOBSHITE_PANEL_ORIGIN:origin};
  assert.equal(authorize(req(JSON.stringify(save)),env),200);
  assert.equal(authorize(req(JSON.stringify(save),{origin:"https://example.invalid"}),env),403);
  assert.equal(authorize(req(JSON.stringify(save),{authorization:"Bearer wrong"}),env),401);
  assert.deepEqual(await readRequest(req(JSON.stringify(save))),save);
  await assert.rejects(readRequest(req(JSON.stringify(save)+" ".repeat(4096))));
});
