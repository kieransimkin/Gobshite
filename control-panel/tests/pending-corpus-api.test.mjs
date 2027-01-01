import {test} from "node:test";
import assert from "node:assert/strict";
import {authorize,validateRequest,readRequest} from "../lib/review-api.mjs";
const id="a".repeat(64);
const list={operation:"corpus-list",after:null};
const detail={operation:"corpus-detail",clip_id:id};
const audio={...detail,operation:"corpus-audio"};
const token="x".repeat(48),origin="http://127.0.0.1:3000";
const req=(body,extra={})=>new Request(origin+"/api/review",{method:"POST",headers:{host:"127.0.0.1:3000",
  origin,authorization:"Bearer "+token,"content-type":"application/json",...extra},body});
test("pending corpus requests carry only bounded clip IDs or cursors",()=>{
  for(const r of [list,{...list,after:id},detail,audio])assert.deepEqual(validateRequest(r),r);
  for(const r of [{...list,after:"x"},{...list,limit:500},{...detail,clip_id:id+"\n"},
    {...detail,registry:"/private/corpus.sqlite"},{...audio,path:"/private.wav"},{...detail,operation:"corpus-review"}])
    assert.throws(()=>validateRequest(r));
});
test("pending requests keep same-origin authorization and small body cap",async()=>{
  const env={GOBSHITE_PANEL_TOKEN:token,GOBSHITE_PANEL_ORIGIN:origin};
  assert.equal(authorize(req(JSON.stringify(audio)),env),200);
  assert.equal(authorize(req(JSON.stringify(audio),{origin:"https://example.invalid"}),env),403);
  assert.equal(authorize(req(JSON.stringify(audio),{authorization:"Bearer wrong"}),env),401);
  assert.deepEqual(await readRequest(req(JSON.stringify(audio))),audio);
  await assert.rejects(readRequest(req(JSON.stringify(detail)+" ".repeat(4096))));
});
