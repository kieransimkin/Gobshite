import {test} from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readCorpusPage,readCorpusDetail,relativeSeconds,verifyCorpusWave} from "../lib/pending-corpus.mjs";
const schema="gobshite.panel-pending-corpus.v1",id="a".repeat(64);
const page={schema,clip_ids:[id],next_after:null,training_authorized:false};
const pcm=Buffer.alloc(16000),wav=Buffer.alloc(44+pcm.length);
wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);wav.writeUInt32LE(16,16);
wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(8000,24);wav.writeUInt32LE(16000,28);
wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(pcm.length,40);pcm.copy(wav,44);
const detail={schema,clip_id:id,decision:"pending",training_authorized:false,final_review_required:true,export_authorized:false,
  audio:{sample_rate:8000,channels:1,frames:8000,source_frames:[1000,9000],pcm_sha256:createHash("sha256").update(pcm).digest("hex")},
  transcript:"Hello there",words:[{text:"Hello",start:1000,end:4000,confidence:.99,phones:["h","ə"]},{text:"there",start:5000,end:8000,confidence:.98,phones:["ð","ɛː"]}],
  quality_intervals:[{start:900,end:9100,speech_quality:.95,clean_background:.96,overlap:0,music:0,clipped:0,bandwidth_hz:4000,aligned:true}],
  origin:{source_id:"fixture",source_kind:"interview",publisher:"Synthetic source",received_utc:"2026-12-31T00:00:00+00:00",capture_receipt_sha256:"b".repeat(64)},
  context_inventory:[{field:"region",status:"human-reviewed",interval:null}],qualification_sha256:"c".repeat(64),pipeline_sha256:"d".repeat(64)};
test("ordered unique bounded cursor pages",()=>{
  assert.equal(readCorpusPage(page),page);
  const ids=Array.from({length:12},(_,i)=>i.toString(16).padStart(64,"0"));
  assert.equal(readCorpusPage({...page,clip_ids:ids,next_after:ids.at(-1)}).clip_ids.length,12);
  for(const p of [{...page,clip_ids:[id,id]},{...page,clip_ids:[id+"\n"]},{...page,next_after:id},{...page,training_authorized:true}])assert.throws(()=>readCorpusPage(p));
  assert.throws(()=>readCorpusPage(page,id));
});
test("exact pending identity and no approval flags",()=>{
  assert.equal(readCorpusDetail(detail,id),detail);
  for(const changes of [{clip_id:"b".repeat(64)},{decision:"approved"},{export_authorized:true},{training_authorized:true},{final_review_required:false},{grant:{}}])assert.throws(()=>readCorpusDetail({...detail,...changes},id));
});
test("native clock and reviewed word bounds",()=>{
  for(const changes of [{frames:7999},{channels:3},{source_frames:[1000,9001]},{pcm_sha256:"unknown"}])assert.throws(()=>readCorpusDetail({...detail,audio:{...detail.audio,...changes}},id));
  for(const words of [[{...detail.words[0],end:9999}],[...detail.words].reverse(),[{...detail.words[0],confidence:2}]])assert.throws(()=>readCorpusDetail({...detail,words},id));
  assert.equal(relativeSeconds(5000,detail.audio),.5);assert.throws(()=>relativeSeconds(999,detail.audio));
});
test("quality intervals retain source clocks and context is restricted",()=>{
  assert.equal(readCorpusDetail(detail,id).quality_intervals[0].start,900);
  for(const change of [{start:9001,end:9100},{bandwidth_hz:4001},{aligned:"yes"},{clipped:-1}])assert.throws(()=>readCorpusDetail({...detail,quality_intervals:[{...detail.quality_intervals[0],...change}]},id));
  assert.throws(()=>readCorpusDetail({...detail,context_inventory:[{...detail.context_inventory[0],value:"private"}]},id));
  assert.throws(()=>readCorpusDetail({...detail,origin:{...detail.origin,reference:"private"}},id));
});
test("native WAV layout and digest match before playback",async()=>{
  const bytes=Uint8Array.from(wav).buffer;
  assert.equal(await verifyCorpusWave(bytes,detail.audio),bytes);
  const tampered=bytes.slice(0);new Uint8Array(tampered)[44]=1;
  await assert.rejects(verifyCorpusWave(tampered,detail.audio),/digest/);
  const bad=bytes.slice(0);new DataView(bad).setUint32(24,16000,true);
  await assert.rejects(verifyCorpusWave(bad,detail.audio));
});
