import { test } from "node:test";
import assert from "node:assert/strict";
import { authorize, validateRequest, readRequest, invoke, audioResponse } from "../lib/review-api.mjs";
const token = "a".repeat(48), origin = "http://127.0.0.1:3000";
const env = { GOBSHITE_PANEL_TOKEN: token, GOBSHITE_PANEL_ORIGIN: origin };
function req(extra={}, body=JSON.stringify({operation:"list",after:null})) {
  return new Request(origin+"/api/review", {method:"POST",headers:{host:"127.0.0.1:3000",origin,authorization:"Bearer "+token,"content-type":"application/json",...extra},body});
}
test("same origin token accepted",()=>assert.equal(authorize(req(),env),200));
test("missing token configuration fails closed",()=>assert.equal(authorize(req(),{}),503));
test("bad token rejected",()=>assert.equal(authorize(req({authorization:"Bearer wrong"}),env),401));
test("cross origin rejected",()=>assert.equal(authorize(req({origin:"https://attacker.invalid"}),env),403));
test("DNS rebinding host rejected",()=>assert.equal(authorize(req({host:"attacker.invalid"}),env),403));
test("cross-site header rejected",()=>assert.equal(authorize(req({"sec-fetch-site":"cross-site"}),env),403));
test("non-loopback config rejected",()=>assert.equal(authorize(req(),{...env,GOBSHITE_PANEL_ORIGIN:"https://public.invalid"}),503));
test("paths and unknown operations rejected",()=>{for(const payload of [{operation:"audio",item:"../../secret",prepared_pin:token},{operation:"list",after:null,path:"/private"},{operation:"stage",item:token}])assert.throws(()=>validateRequest(payload));});
test("strict ID and pagination",()=>{assert.deepEqual(validateRequest({operation:"detail",item:"b".repeat(64),prepared_pin:"c".repeat(64)}),{operation:"detail",item:"b".repeat(64),prepared_pin:"c".repeat(64)});assert.throws(()=>validateRequest({operation:"list",after:"X".repeat(64)}));});
test("body cap",async()=>{await assert.rejects(readRequest(req({},"x".repeat(4097))));});
test("valid JSON body and content type",async()=>{assert.deepEqual(await readRequest(req()),{operation:"list",after:null});await assert.rejects(readRequest(req({"content-type":"text/plain"})));});
test("no subprocess without configured paths",async()=>{await assert.rejects(invoke({operation:"list",after:null},undefined,{}),{status:503});});
const wav = Buffer.alloc(100);wav.write("RIFF",0);wav.write("WAVE",8);const payload={wav_base64:wav.toString("base64")};
test("full WAV private response",async()=>{const res=audioResponse(payload,null);assert.equal(res.status,200);assert.equal(res.headers.get("cache-control"),"private, no-store");assert.equal((await res.arrayBuffer()).byteLength,100);});
test("bounded audio ranges",async()=>{for(const [range,start,end] of [["bytes=0-9",0,9],["bytes=90-",90,99],["bytes=-5",95,99],["bytes=98-1000",98,99]]){const res=audioResponse(payload,range);assert.equal(res.status,206);assert.equal(res.headers.get("content-range"),"bytes "+start+"-"+end+"/100");assert.equal((await res.arrayBuffer()).byteLength,end-start+1);}});
test("invalid ranges",()=>{for(const range of ["bytes=100-","bytes=8-1","bytes=0-1,3-4","bytes=-0","items=0-1"])assert.equal(audioResponse(payload,range).status,416);});
test("non-WAV rejected",()=>assert.throws(()=>audioResponse({wav_base64:Buffer.alloc(100).toString("base64")},null)));

const dismissal = {operation:"dismiss",item:"a".repeat(64),prepared_pin:"b".repeat(64),observation_pin:"c".repeat(64),reason:"quality"};
test("dismissal accepts only fixed reasons and pinned evidence",()=>{
  for(const reason of ["not-useful","speaker-uncertain","quality","rights","duplicate","other"])
    assert.deepEqual(validateRequest({...dismissal,reason}),{...dismissal,reason});
  for(const bad of [{reason:"free form"},{reason:["quality"]},{reason:null},{item:"../private"},{prepared_pin:"A".repeat(64)},{observation_pin:null},{path:"/private"},{stage_inputs:{}},{operation:"stage"}])
    assert.throws(()=>validateRequest({...dismissal,...bad}));
  const {observation_pin,...missing}=dismissal;
  assert.throws(()=>validateRequest(missing));
});
test("mutation retains same-origin bearer and body checks",async()=>{
  assert.equal(authorize(req({origin:"https://attacker.invalid"},JSON.stringify(dismissal)),env),403);
  assert.equal(authorize(req({authorization:"Bearer wrong"},JSON.stringify(dismissal)),env),401);
  assert.deepEqual(await readRequest(req({},JSON.stringify(dismissal))),dismissal);
});
