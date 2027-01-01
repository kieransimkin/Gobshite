import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createRequire} from "node:module";
import ts from "typescript";
const require=createRequire(import.meta.url);
const source=readFileSync(new URL("../app/ivie/timing-editor.tsx",import.meta.url),"utf8");
const result=ts.transpileModule(source,{reportDiagnostics:true,compilerOptions:{
  target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}});
assert.equal(result.diagnostics.length,0);
const exports={};
new Function("require","exports",result.outputText)(require,exports);
const {readPacket,validClips,readDraft,makeSubmission}=exports;
const t={task_id:"a".repeat(64),audio_sha256:"b".repeat(64),rate:16000,channels:1,frames:96000};
const p={packet_sha256:"c".repeat(64),tasks:[t],training_authorized:false};
const clips=[{start:0,end:48000,spans:[{start:2000,end:9000,kind:"word"},{start:12000,end:17000,kind:"uncertain"}]}];
const row={task_id:t.task_id,audio_sha256:t.audio_sha256,status:"reviewed",clips,reason:""};
const draft={schema:"gobshite.ivie-timing-draft.v1",packet_sha256:p.packet_sha256,rows:[row],evidence:"Synthetic independently reviewed evidence."};
test("packet pins and clock",()=>{
  assert.equal(readPacket(p),p);
  assert.throws(()=>readPacket({...p,tasks:[t,t]}));
  assert.throws(()=>readPacket({...p,tasks:[{...t,frames:1}]}));
});
test("native intervals and nonoverlap",()=>{
  assert.equal(validClips(clips,t),true);
  assert.equal(validClips([...clips,...clips],t),false);
  assert.equal(validClips([{...clips[0],end:47999}],t),false);
  assert.equal(validClips([{...clips[0],spans:[{start:1,end:1,kind:"word"}]}],t),false);
});
test("private draft binding and incomplete state",()=>{
  assert.equal(readDraft(draft,p),draft);
  const pending={...row,status:"pending",clips:[{start:0,end:0,spans:[]}]};
  assert.equal(readDraft({...draft,rows:[pending]},p).rows[0],pending);
  assert.throws(()=>readDraft({...draft,rows:[{...pending,status:"reviewed"}]},p));
  assert.throws(()=>readDraft({...draft,rows:[{...row,audio_sha256:"d".repeat(64)}]},p));
  assert.throws(()=>readDraft({...draft,rows:[{...row,prediction:"injected"}]},p));
});
test("complete reviewed packet and explicit exclusions",()=>{
  assert.equal(makeSubmission(p,[row],draft.evidence).training_authorized,false);
  assert.throws(()=>makeSubmission(p,[{...row,status:"pending"}],draft.evidence));
  assert.throws(()=>makeSubmission(p,[row],"short"));
  const excluded={...row,status:"unusable",clips:[],reason:"Recording cannot be independently reviewed."};
  assert.equal(makeSubmission(p,[excluded],draft.evidence).tasks[0].reason,excluded.reason);
  assert.throws(()=>makeSubmission(p,[{...excluded,clips}],draft.evidence));
});
