import { test } from "node:test";
import assert from "node:assert/strict";
import { authorize, validateRequest, readRequest } from "../lib/review-api.mjs";
const token="x".repeat(48), origin="http://127.0.0.1:3000";
const load={operation:"draft-load",item:"a".repeat(64),prepared_pin:"b".repeat(64),observation_pin:"c".repeat(64)};
const save={...load,operation:"draft-save",rows:[{text:"hello",start:"",end:""}],confirmed:false,expected_sha256:null};
function req(body,extra={}) {
  return new Request(origin+"/api/review",{method:"POST",headers:{host:"127.0.0.1:3000",origin,authorization:"Bearer "+token,"content-type":"application/json",...extra},body});
}
test("load and incomplete save requests",()=>{
  assert.deepEqual(validateRequest(load),load);assert.deepEqual(validateRequest(save),save);
  assert.deepEqual(validateRequest({...save,expected_sha256:"d".repeat(64)}),{...save,expected_sha256:"d".repeat(64)});
});
test("strict request shape and pins",()=>{
  for(const bad of [{path:"/private"},{observation_pin:"x"},{prepared_pin:null},{expected_sha256:1},{confirmed:"true"},{rows:[]},{operation:"stage"}]) assert.throws(()=>validateRequest({...save,...bad}));
  assert.throws(()=>validateRequest({...load,rows:[]}));
});
test("strict row bounds",()=>{
  for(const row of [{text:"x".repeat(121),start:"",end:""},{text:"a\u0000b",start:"",end:""},{text:"a",start:0,end:"1"},{text:"a",start:"1.5",end:"2"},{text:"a",start:"0",end:"1",path:"secret"},{text:"a",start:"0",end:"1".repeat(13)}])
    assert.throws(()=>validateRequest({...save,rows:[row]}));
  assert.throws(()=>validateRequest({...save,rows:Array(301).fill(save.rows[0])}));
});
test("larger draft allowed without widening other operation cap",async()=>{
  const large={...save,rows:Array(300).fill({text:"語".repeat(120),start:"",end:""})};
  assert.ok(Buffer.byteLength(JSON.stringify(large))>4096);
  assert.deepEqual(await readRequest(req(JSON.stringify(large))),large);
  await assert.rejects(readRequest(req(JSON.stringify(load)+" ".repeat(4096))));
  await assert.rejects(readRequest(req(JSON.stringify(save)+" ".repeat(256*1024))));
});
test("draft mutations retain authorization boundary",async()=>{
  const env={GOBSHITE_PANEL_TOKEN:token,GOBSHITE_PANEL_ORIGIN:origin};
  assert.equal(authorize(req(JSON.stringify(save)),env),200);
  assert.equal(authorize(req(JSON.stringify(save),{origin:"https://example.invalid"}),env),403);
  assert.equal(authorize(req(JSON.stringify(save),{authorization:"Bearer wrong"}),env),401);
  await assert.rejects(readRequest(req(JSON.stringify(save),{"content-type":"text/plain"})));
});
