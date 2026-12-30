import {test} from 'node:test';
import assert from 'node:assert/strict';
import {validIntervals,addInterval,sameAcoustic,readAcousticResponse} from '../lib/acoustic-storage.mjs';
const row={start:10,end:20,background:'clean',overlap:'uncertain',music:'absent',clipping:'not-audible',clarity:'clear'};
const binding={item_id:'a'.repeat(64),prepared_sha256:'b'.repeat(64),observation_sha256:'c'.repeat(64),frames:100,source_start:1000};
const response=(changes={},outer={})=>({draft:{draft_sha256:'d'.repeat(64),record:{schema:'gobshite.youtube-acoustic-draft.v1',binding,revision:1,intervals:[row],human_confirmation_declared:true,training_authorized:false,...changes},...outer}});
test('partial, empty and uncertain observations',()=>{
  assert.equal(validIntervals([],false,100),true);
  assert.equal(validIntervals([],true,100),false);
  assert.equal(validIntervals([row],true,100),true);
  assert.equal(validIntervals([{...row,clarity:null}],false,100),true);
  assert.equal(validIntervals([{...row,clarity:null}],true,100),false);
});
test('bounded native coordinates and strict field values',()=>{
  for(const bad of [{start:-1},{start:1.5},{end:101},{end:10},{end:true},{clipping:false},{background:'perfect'},{bandwidth_hz:24000}]) assert.equal(validIntervals([{...row,...bad}],false,100),false);
  assert.equal(validIntervals([row,row],false,100),false);
  assert.equal(validIntervals(Array.from({length:13},(_,i)=>({...row,start:i,end:i+1})),false,100),false);
});
test('waveform intervals sorted, touching allowed, overlap rejected',()=>{
  const next=addInterval([row],{start:0,end:10},100);
  assert.equal(next[0].start,0);assert.equal(next[0].clarity,null);assert.equal(next[1],row);
  assert.equal(addInterval([row],{start:19,end:30},100),null);
  assert.equal(addInterval([row],null,100),null);
  assert.equal(addInterval([row],{start:20,end:100},100).length,2);
});
test('dirty tracking includes every field and confirmation',()=>{
  const saved=response().draft;
  assert.ok(sameAcoustic([],false,null));assert.ok(sameAcoustic([row],true,saved));
  assert.ok(!sameAcoustic([row],false,saved));assert.ok(!sameAcoustic([{...row,overlap:'absent'}],true,saved));
  assert.ok(!sameAcoustic([{...row,end:21}],true,saved));assert.ok(!sameAcoustic([],true,saved));
});
test('empty and bound restore',()=>{
  assert.equal(readAcousticResponse({draft:null},binding),null);
  const r=response();assert.deepEqual(readAcousticResponse(r,binding),r.draft);
  for(const k of Object.keys(binding)) assert.throws(()=>readAcousticResponse(response({binding:{...binding,[k]:'wrong'}}),binding));
});
test('malformed or non-draft receipts rejected',()=>{
  for(const change of [{schema:'other'},{revision:0},{revision:1.5},{training_authorized:true},{human_confirmation_declared:1},{intervals:[]},{intervals:[{...row,clarity:null}]}]) assert.throws(()=>readAcousticResponse(response(change),binding));
  assert.throws(()=>readAcousticResponse(response({}, {draft_sha256:'d'.repeat(64)+'\n'}),binding));
});
test('save acknowledgement requires exact submitted content and newer revision',()=>{
  const submitted={intervals:[row],confirmed:true,previousRevision:1};
  const r=response({revision:2});assert.deepEqual(readAcousticResponse(r,binding,submitted),r.draft);
  for(const change of [{revision:1},{revision:2,human_confirmation_declared:false},{revision:2,intervals:[{...row,end:21}]}]) assert.throws(()=>readAcousticResponse(response(change),binding,submitted));
  assert.throws(()=>readAcousticResponse({draft:null},binding,submitted));
});
