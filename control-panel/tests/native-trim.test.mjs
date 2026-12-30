import { test } from "node:test";
import assert from "node:assert/strict";
import { validRange, parseRange, frameAt, dragRange, nativeWave, sliceNativeWave } from "../lib/native-trim.mjs";

function wav(rate, channels, frames) {
  const b = Buffer.alloc(44 + frames * channels * 2);
  b.write("RIFF", 0); b.writeUInt32LE(b.length - 8, 4); b.write("WAVEfmt ", 8);
  b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(channels, 22);
  b.writeUInt32LE(rate, 24); b.writeUInt32LE(rate * channels * 2, 28);
  b.writeUInt16LE(channels * 2, 32); b.writeUInt16LE(16, 34); b.write("data", 36);
  b.writeUInt32LE(b.length - 44, 40);
  for (let i = 44; i < b.length; i++) b[i] = (i * 19) % 251;
  return Uint8Array.from(b).buffer;
}
test("half-open frame bounds", () => {
  assert.equal(validRange(0, 1, 1), true);
  for (const [a,b,n] of [[0,0,1],[-1,1,2],[1,0,2],[0,3,2],[0,1.1,2],[true,1,2],[0,Infinity,2],[0,1,0]]) assert.equal(validRange(a,b,n), false);
});
test("numeric draft is strictly integral", () => {
  assert.deepEqual(parseRange("0001","3",4),{start:1,end:3});
  for(const a of ["", "-1", "1.0", "1e0", " 1", "1\n", "9007199254740992", null, 1]) assert.equal(parseRange(a,"3",4),null);
});
test("pointer position clamps and rounds",()=>{
  assert.equal(frameAt(-.1,100),0);assert.equal(frameAt(1.1,100),100);assert.equal(frameAt(.255,100),26);
  assert.throws(()=>frameAt(NaN,100));assert.throws(()=>frameAt(.5,0));
});
test("reverse drag and single-frame edges",()=>{
  assert.deepEqual(dragRange(8,2,10),{start:2,end:8});assert.deepEqual(dragRange(0,0,10),{start:0,end:1});assert.deepEqual(dragRange(10,10,10),{start:9,end:10});
  assert.throws(()=>dragRange(-1,3,10));assert.throws(()=>dragRange(1.5,3,10));
});
for(const [rate,channels] of [[44100,1],[48000,2],[96000,2]]) test(`exact PCM slice ${rate}/${channels}`,()=>{
  const source=wav(rate,channels,10), before=source.slice(0), align=channels*2;
  const result=sliceNativeWave(source,rate,channels,10,2,7);
  assert.equal(nativeWave(result,rate,channels,5),align);
  assert.deepEqual(new Uint8Array(result,44),new Uint8Array(source,44+2*align,5*align));
  assert.deepEqual(source,before);
  assert.deepEqual(sliceNativeWave(source,rate,channels,10,0,10),source);
});
test("selection rejects invalid ranges and mismatched metadata",()=>{
  const source=wav(48000,2,10);
  for(const [a,b] of [[0,0],[1,11],[-1,1],[1.5,2]]) assert.throws(()=>sliceNativeWave(source,48000,2,10,a,b));
  for(const [r,c,f] of [[44100,2,10],[48000,1,10],[48000,2,11]]) assert.throws(()=>nativeWave(source,r,c,f));
});
test("malformed WAV header and truncated payload rejected",()=>{
  const source=wav(48000,2,10);
  for(const i of [0,4,8,12,16,20,22,24,28,32,34,36,40]) {const b=source.slice(0);new Uint8Array(b)[i]^=1;assert.throws(()=>nativeWave(b,48000,2,10));}
  assert.throws(()=>nativeWave(source.slice(0,-1),48000,2,10));
  assert.throws(()=>nativeWave(new ArrayBuffer(8*1024**2+1),48000,2,10));
});
