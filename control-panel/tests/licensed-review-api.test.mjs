import {test} from "node:test";
import assert from "node:assert/strict";
import {validateRequest,invoke} from "../lib/review-api.mjs";

const pin="a".repeat(64),bound={history_sha256:pin,task_id:pin,pcm_sha256:pin};
test("licensed review operations bind exact task evidence without paths",()=>{
  const list={operation:"licensed-review-list"};
  const audio={operation:"licensed-review-audio",...bound};
  const save={operation:"licensed-review-save",...bound,confirmed:true,decision:"useful"};
  for(const data of [list,audio,save])assert.deepEqual(validateRequest(data),data);
  for(const data of [{...list,path:"/private"},{...audio,task_id:"../secret"},
    {...save,confirmed:false},{...save,decision:"approved"},{...save,pcm_sha256:""},
    {...save,store:"/private"}])assert.throws(()=>validateRequest(data));
});
test("licensed review cannot spawn without host-only configuration",async()=>{
  for(const env of [{},{GOBSHITE_PANEL_PYTHON:"/python",
    GOBSHITE_PANEL_LIBRIVOX_HISTORY:"/private/history.json",
    GOBSHITE_PANEL_LIBRIVOX_HISTORY_SHA256:pin}])
    await assert.rejects(invoke({operation:"licensed-review-list"},undefined,env),{status:503});
});


test("historical review rejects ambiguous or malformed host configuration",async()=>{
  const base={GOBSHITE_PANEL_PYTHON:"/python",GOBSHITE_PANEL_STATE:"/private/state",
    GOBSHITE_LIBRIVOX_REVIEW_STORE:"/private/reviews.json"};
  for(const env of [{...base,GOBSHITE_PANEL_STATE:"relative"},
    {...base,GOBSHITE_PANEL_LIBRIVOX_HISTORY_PAGE:"32"},
    {...base,GOBSHITE_PANEL_LIBRIVOX_MODEL_SHA256:"wrong"},
    {...base,GOBSHITE_LICENSED_SPEECH_SCHEDULE:"relative.json"},
    {...base,GOBSHITE_LICENSED_SPEECH_SCHEDULE:"/private/schedule.json",
      GOBSHITE_LICENSED_SPEECH_QUEUE:"/private/queue.json"},
    {...base,GOBSHITE_LICENSED_SPEECH_QUEUE:"/private/queue.json",
      GOBSHITE_PANEL_LIBRIVOX_HISTORY:"/private/history.json"}])
    await assert.rejects(invoke({operation:"licensed-review-list"},undefined,env),{status:503});
});


test("historical navigation is bounded and retains exact review bindings",()=>{
  const scope={model_sha256:pin,page:31};
  const list={operation:"licensed-review-list",...scope};
  const save={operation:"licensed-review-save",...scope,...bound,confirmed:true,decision:"useful"};
  for(const data of [{operation:"licensed-review-catalogue"},list,save])
    assert.deepEqual(validateRequest(data),data);
  for(const data of [{...list,page:32},{...list,page:-1},{...list,page:0.5},
    {...list,model_sha256:"../private"},{operation:"licensed-review-list",page:0},
    {...save,path:"/private"},{...save,confirmed:false},
    {operation:"licensed-review-catalogue",...scope}])
    assert.throws(()=>validateRequest(data));
});
