import {test} from "node:test";
import assert from "node:assert/strict";
import {CHECKS,emptyReview,validReview,reviewReference,readReference,readReceipt,readStatus} from "../lib/final-review.mjs";
const id="a".repeat(64),schema="gobshite.panel-corpus-decision.v1";
const review={speaker:"speaker-fixture",dialect:"Scouse",transcript:"Éy up — ɜː, 🐌",evidence:"Synthetic host evidence reference é",
  checks:Object.fromEntries(Object.keys(CHECKS).map(k=>[k,true]))};
const expected="6d28b757f56eebbd4d3c6a929ea59bc0d0a820b3d185b4b3f15dd1db7c9b038d";
const ref={clip_id:id,decision:"approved",request_sha256:expected};
const receipt={...ref,schema,review_sha256:"b".repeat(64),reviewed_utc:"2026-12-31T00:00:00+00:00",training_authorized:false,export_authorized:false};
const status={schema,clip_id:id,decision:"pending",receipt:null,training_authorized:false,export_authorized:false};
test("explicit eight checks and bounded fields",()=>{
 assert.equal(Object.keys(CHECKS).length,8);assert.equal(Object.values(emptyReview("hello").checks).every(v=>v===false),true);
 assert.equal(validReview(review,"approved"),true);
 const partial={...review,checks:{...review.checks,privacy:false}};
 assert.equal(validReview(partial,"approved"),false);assert.equal(validReview(partial,"rejected"),true);
 for(const change of [{speaker:"x\n"},{dialect:" "},{transcript:"!!!"},{evidence:"short"},{checks:{}},{transcript:"\uD800"},{extra:true}])
  assert.equal(validReview({...review,...change},"approved"),false);
});
test("Unicode request digest matches Python canonical fixture",async()=>{
 assert.deepEqual(await reviewReference(id,"approved",review),ref);
 const reordered={...review,checks:Object.fromEntries(Object.entries(review.checks).reverse())};
 assert.deepEqual(await reviewReference(id,"approved",reordered),ref);
 for(const change of [{evidence:review.evidence+" "},{transcript:"changed"},{speaker:"other"}])
  assert.notEqual((await reviewReference(id,"approved",{...review,...change})).request_sha256,expected);
 assert.notEqual((await reviewReference(id,"rejected",review)).request_sha256,expected);
 await assert.rejects(reviewReference("bad","approved",review));
});
test("recovery references contain no private fields",()=>{
 assert.deepEqual(readReference(ref),ref);
 for(const change of [{request_sha256:"bad"},{decision:"pending"},{transcript:"private"},{clip_id:id+"\n"}])
  assert.throws(()=>readReference({...ref,...change}));
});
test("receipt verification binds exact request and denies authorization",()=>{
 assert.equal(readReceipt(receipt,id,ref),receipt);
 for(const change of [{decision:"rejected"},{request_sha256:"c".repeat(64)},{clip_id:"c".repeat(64)},{review_sha256:"bad"},{export_authorized:true},{training_authorized:true},{reviewed_utc:"bad"},{speaker:"private"}])
  assert.throws(()=>readReceipt({...receipt,...change},id,ref));
});
test("status distinguishes pending, terminal and inconsistent responses",()=>{
 assert.equal(readStatus(status,id),status);
 assert.equal(readStatus({...status,decision:"approved",receipt},id).receipt,receipt);
 for(const changes of [{receipt},{decision:"approved"},{decision:"rejected",receipt},{export_authorized:true},{clip_id:"c".repeat(64)}])
  assert.throws(()=>readStatus({...status,...changes},id));
});
