import {test} from "node:test";
import assert from "node:assert/strict";
import {authorize,validateRequest,readRequest} from "../lib/review-api.mjs";
const base={item:"a".repeat(64),prepared_pin:"b".repeat(64),observation_pin:"c".repeat(64)};
const load={...base,operation:"phonetic-load",transcript_pin:"d".repeat(64)};
const row={word_index:0,status:"annotated",phones:[{phone:"ɜː",start:10,end:70}]};
const save={...load,operation:"phonetic-save",rows:[row],confirmed:false,expected_sha256:null};
const hypotheses={...base,operation:"phone-hypotheses",word_index:null};
const token="x".repeat(48), origin="http://127.0.0.1:3000";
function req(body,extra={}) {
  return new Request(origin+"/api/review",{method:"POST",headers:{host:"127.0.0.1:3000",origin,authorization:"Bearer "+token,"content-type":"application/json",...extra},body});
}
test("valid bound phonetic requests and explicit uncertainty",()=>{
  for(const r of [load,save,hypotheses,{...hypotheses,word_index:299},{...save,rows:[{word_index:0,status:"uncertain",phones:[]}]}])
    assert.deepEqual(validateRequest(r),r);
});
test("reject invalid identities, word indices and extra fields",()=>{
  for(const bad of [{transcript_pin:null},{transcript_pin:"d".repeat(64)+"\n"},{expected_sha256:1},{path:"private"},{confirmed:"true"},{rows:[row,row]},{rows:[{...row,word_index:300}]},{rows:[{...row,word_index:true}]}])
    assert.throws(()=>validateRequest({...save,...bad}));
  for(const index of [-1,300,1.5,true,"1"]) assert.throws(()=>validateRequest({...hypotheses,word_index:index}));
});
test("reject malformed native phone bounds and symbols",()=>{
  for(const bad of [{start:-1},{start:1.1},{end:10},{phone:""},{phone:"two phones"},{phone:"a".repeat(65)},{phone:"\uD800"},{confidence:1}])
    assert.throws(()=>validateRequest({...save,rows:[{...row,phones:[{...row.phones[0],...bad}]}]}));
  assert.throws(()=>validateRequest({...save,rows:[{...row,status:"uncertain"}]}));
  assert.throws(()=>validateRequest({...save,rows:[{...row,phones:[]}]}));
  assert.throws(()=>validateRequest({...save,rows:[{...row,phones:[row.phones[0],{phone:"t",start:69,end:80}]}]}));
});
test("body limits remain operation-specific and authorization unchanged",async()=>{
  const large={...save,rows:Array.from({length:100},(_,word_index)=>({...row,word_index,phones:[{phone:"ʃ".repeat(64),start:10,end:70}]}))};
  assert.ok(Buffer.byteLength(JSON.stringify(large))>4096);
  assert.deepEqual(await readRequest(req(JSON.stringify(large))),large);
  await assert.rejects(readRequest(req(JSON.stringify(load)+" ".repeat(4096))));
  await assert.rejects(readRequest(req(JSON.stringify(save)+" ".repeat(256*1024))));
  const env={GOBSHITE_PANEL_TOKEN:token,GOBSHITE_PANEL_ORIGIN:origin};
  assert.equal(authorize(req(JSON.stringify(save)),env),200);
  assert.equal(authorize(req(JSON.stringify(save),{origin:"https://example.invalid"}),env),403);
  assert.equal(authorize(req(JSON.stringify(save),{authorization:"Bearer wrong"}),env),401);
});
