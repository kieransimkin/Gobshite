import test from 'node:test';
import assert from 'node:assert/strict';
import {readReadiness,revisionMismatch,EXTERNAL} from '../lib/readiness.mjs';
const binding={item_id:'a'.repeat(64),prepared_sha256:'b'.repeat(64),observation_sha256:'c'.repeat(64),frames:48000,source_start:1000};
const summary={sha256:'d'.repeat(64),revision:1,confirmed:true};
const clear={schema:'gobshite.youtube-review-readiness.v1',binding,transcript:summary,acoustic:summary,phonetic:summary,word_span:[100,10100],word_count:2,acoustic_interval_count:1,acoustic_complete_count:1,word_span_frames:10000,assessed_word_span_frames:10000,clear_word_span_frames:10000,phonetic_word_count:2,uncertain_word_count:0,phonetic_gap_frames:0,draft_blockers:[],external_checks_not_performed:Object.keys(EXTERNAL),draft_checks_clear:true,submission_authorized:false,training_authorized:false};
const empty={...clear,transcript:null,acoustic:null,phonetic:null,word_span:null,word_count:0,acoustic_interval_count:0,acoustic_complete_count:0,word_span_frames:0,assessed_word_span_frames:0,clear_word_span_frames:0,phonetic_word_count:0,draft_blockers:['transcript-unconfirmed','acoustic-unconfirmed','phonetic-unconfirmed'],draft_checks_clear:false};
const partial={...clear,assessed_word_span_frames:8000,clear_word_span_frames:6000,uncertain_word_count:1,phonetic_gap_frames:480,draft_blockers:['word-span-acoustic-coverage-incomplete','word-span-acoustic-defect-or-uncertainty','phonetic-uncertainty','phonetic-coverage-gaps'],draft_checks_clear:false};
const draft={draft_sha256:summary.sha256,record:{revision:1,human_confirmation_declared:true}};
test('accepts empty, clear and partial snapshots without authorization',()=>{
 for(const r of [empty,clear,partial])assert.equal(readReadiness(r,binding),r);
});
test('rejects identity changes, extra fields and authorization',()=>{
 for(const r of [{...clear,binding:{...binding,source_start:1001}},{...clear,unexpected:true},{...clear,submission_authorized:true},{...clear,training_authorized:true}])assert.throws(()=>readReadiness(r,binding));
});
test('rejects impossible coverage, counts and spans',()=>{
 for(const r of [{...clear,clear_word_span_frames:10001},{...clear,acoustic_complete_count:2},{...clear,phonetic_word_count:3},{...clear,word_span:[100,49000]},{...clear,phonetic_gap_frames:-1}])assert.throws(()=>readReadiness(r,binding));
});
test('requires exact blocker list and unchecked independent requirements',()=>{
 for(const r of [{...partial,draft_blockers:[]},{...partial,draft_checks_clear:true},{...clear,external_checks_not_performed:[]},{...clear,draft_blockers:['unknown']}])assert.throws(()=>readReadiness(r,binding));
});
test('rejects contradictory missing or unconfirmed draft summaries',()=>{
 for(const r of [{...clear,transcript:null},{...clear,acoustic:null},{...clear,phonetic:null},{...clear,transcript:{...summary,confirmed:false}},{...clear,phonetic:{...summary,revision:0}}])assert.throws(()=>readReadiness(r,binding));
});
test('compares loaded digests, revision and confirmation, not unloaded phones',()=>{
 assert.equal(revisionMismatch(clear,draft,draft,draft,true),false);
 assert.equal(revisionMismatch(clear,draft,draft,null,false),false);
 assert.equal(revisionMismatch(clear,draft,draft,null,true),true);
 assert.equal(revisionMismatch(clear,{...draft,draft_sha256:'e'.repeat(64)},draft,draft,true),true);
 assert.equal(revisionMismatch(clear,draft,{...draft,record:{...draft.record,revision:2}},draft,true),true);
 assert.equal(revisionMismatch(clear,draft,draft,{...draft,record:{...draft.record,human_confirmation_declared:false}},true),true);
 assert.equal(revisionMismatch(empty,null,null,null,true),false);
 assert.equal(revisionMismatch(null,null,null,null,false),false);
});
