import { test } from "node:test";
import assert from "node:assert/strict";
import { validateRequest, readRequest, invoke } from "../lib/review-api.mjs";
const pin="a".repeat(64);
test("IViE operations are packet-bound and path-free",()=>{
  for(const data of [{operation:"ivie-packet"},
    {operation:"ivie-detail",packet_sha256:pin,task_id:pin},
    {operation:"ivie-audio",packet_sha256:pin,task_id:pin},
    {operation:"ivie-submit",packet_sha256:pin,submission:{packet_sha256:pin}}])
    assert.deepEqual(validateRequest(data),data);
  for(const data of [{operation:"ivie-packet",path:"/private"},
    {operation:"ivie-detail",packet_sha256:pin,task_id:"../private"},
    {operation:"ivie-audio",packet_sha256:pin,task_id:pin,path:"/private"},
    {operation:"ivie-submit",packet_sha256:pin,submission:{packet_sha256:"b".repeat(64)}},
    {operation:"ivie-proposals"}]) assert.throws(()=>validateRequest(data));
});
test("IViE submission has bounded body and packet binding",async()=>{
  const body=JSON.stringify({operation:"ivie-submit",packet_sha256:pin,
    submission:{packet_sha256:pin,tasks:[],independence_evidence:"x".repeat(5000)}});
  const req=new Request("http://127.0.0.1:3000/api/review",{method:"POST",
    headers:{"content-type":"application/json"},body});
  assert.equal((await readRequest(req)).operation,"ivie-submit");
  assert.throws(()=>validateRequest({operation:"ivie-submit",packet_sha256:pin,
    submission:{packet_sha256:pin,oversized:"x".repeat(256*1024)}}));
});
test("missing or malformed host packet configuration refuses subprocess",async()=>{
  for(const env of [{},{GOBSHITE_PANEL_PYTHON:"/python",GOBSHITE_PANEL_IVIE_ROOT:"/private",
    GOBSHITE_PANEL_IVIE_PACKET:"../private.json"}])
    await assert.rejects(invoke({operation:"ivie-packet"},undefined,env),{status:503});
});
