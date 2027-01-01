import {test} from "node:test";
import assert from "node:assert/strict";
import {authorize,validateRequest,readRequest} from "../lib/review-api.mjs";
const body={operation:"corpus-overview"},origin="http://127.0.0.1:3000",token="x".repeat(48);
const req=(data,extra={})=>new Request(origin+"/api/review",{method:"POST",headers:{host:"127.0.0.1:3000",
  origin,authorization:"Bearer "+token,"content-type":"application/json",...extra},body:data});
test("overview only accepts the exact operation",()=>{
  assert.deepEqual(validateRequest(body),body);
  for(const extra of [{path:"private"},{qualification:"private"},{refresh:true},{limit:10000},{training_authorized:true}])
    assert.throws(()=>validateRequest({...body,...extra}));
});
test("overview retains authorization and small body cap",async()=>{
  const env={GOBSHITE_PANEL_TOKEN:token,GOBSHITE_PANEL_ORIGIN:origin};
  assert.equal(authorize(req(JSON.stringify(body)),env),200);
  assert.equal(authorize(req(JSON.stringify(body),{origin:"https://example.invalid"}),env),403);
  assert.equal(authorize(req(JSON.stringify(body),{authorization:"Bearer wrong"}),env),401);
  assert.deepEqual(await readRequest(req(JSON.stringify(body))),body);
  await assert.rejects(readRequest(req(JSON.stringify(body)+" ".repeat(4096))));
});
