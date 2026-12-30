import { test } from "node:test";
import assert from "node:assert/strict";
import { draftRowsValid, sameDraft, readDraftResponse } from "../lib/draft-storage.mjs";
const binding={item_id:"a".repeat(64),prepared_sha256:"b".repeat(64),observation_sha256:"c".repeat(64),frames:48000,source_start:6480000};
const rows=[{text:"Hello",start:"0",end:"10"},{text:"world",start:"10",end:"100"}];
const blank=[{text:"",start:"",end:""}];
function response(overrides={}, outer={}) {
  return {draft:{draft_sha256:"d".repeat(64),record:{schema:"gobshite.youtube-transcript-draft.v1",binding,
    revision:1,rows,human_confirmation_declared:true,training_authorized:false,...overrides},...outer}};
}
test("empty and restored drafts",()=>{
  assert.equal(readDraftResponse({draft:null},binding),null);
  const r=response();assert.deepEqual(readDraftResponse(r,binding),r.draft);
});
test("incomplete draft may be saved without confirmation",()=>{
  const r=response({rows:blank,human_confirmation_declared:false});assert.deepEqual(readDraftResponse(r,binding),r.draft);
  assert.throws(()=>readDraftResponse(response({rows:blank}),binding));
});
test("draft dirty state compares text, frame strings and confirmation",()=>{
  const saved=response().draft;
  assert.ok(sameDraft(blank,false,null));
  assert.ok(sameDraft(rows,true,saved));
  assert.ok(!sameDraft(rows,false,saved));
  assert.ok(!sameDraft([{...rows[0],start:"1"},rows[1]],true,saved));
  assert.ok(!sameDraft(rows.slice(1),true,saved));
});
test("row shape, Unicode and bounds",()=>{
  assert.ok(draftRowsValid(blank));assert.ok(draftRowsValid([{text:"café 🐌",start:"",end:""}]));
  for(const row of [{text:"x".repeat(121),start:"",end:""},{text:"a\u0080",start:"",end:""},{text:"\uD800",start:"",end:""},
    {text:"a",start:"1e2",end:""},{text:"a",start:1,end:""},{text:"a",start:"1".repeat(13),end:""},{...blank[0],path:"private"}])
    assert.equal(Boolean(draftRowsValid([row])),false);
  assert.equal(draftRowsValid([]),false);assert.equal(draftRowsValid(Array(301).fill(blank[0])),false);
});
test("receipt rejects incorrect identity or clock",()=>{
  for(const key of Object.keys(binding)) assert.throws(()=>readDraftResponse(response({binding:{...binding,[key]:"wrong"}}),binding));
});
test("receipt rejects invalid schema, revision, flags, digest or rows",()=>{
  for(const bad of [{schema:"other"},{revision:0},{revision:1.5},{training_authorized:true},
    {human_confirmation_declared:"yes"},{rows:[{...rows[0],end:"48001"}]},{rows:[rows[0],{...rows[1],start:"9"}]}])
    assert.throws(()=>readDraftResponse(response(bad),binding));
  assert.throws(()=>readDraftResponse(response({}, {draft_sha256:"d".repeat(64)+"\n"}),binding));
  assert.throws(()=>readDraftResponse(response({path:"private"}),binding));
});
test("save receipt requires matching content and advancing revision",()=>{
  const submitted={rows,confirmed:true,previousRevision:1};
  const r=response({revision:2});
  assert.deepEqual(readDraftResponse(r,binding,submitted),r.draft);
  assert.throws(()=>readDraftResponse(response(),binding,submitted));
  assert.throws(()=>readDraftResponse(response({revision:2,human_confirmation_declared:false}),binding,submitted));
  assert.throws(()=>readDraftResponse(response({revision:2,rows:[rows[0]]}),binding,submitted));
  assert.throws(()=>readDraftResponse({draft:null},binding,submitted));
});
