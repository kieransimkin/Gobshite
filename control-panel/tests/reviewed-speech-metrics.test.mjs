import {test} from "node:test";
import assert from "node:assert/strict";
import {readOverview} from "../lib/corpus-overview.mjs";
const schema="gobshite.panel-corpus-overview.v1";
const labels={"conversation-context":["interview","discussion","monologue","narration","spontaneous-dialogue","other","unknown","conflicting"],delivery:["conversational","read","formal","animated","quiet","projected","other","unknown","conflicting"],"recording-conditions":["studio","outdoors","indoor","telephone","remote","other","unknown","conflicting"]};
const region={region:"north-west",clips:3,seconds:12,speaker_diversity:{distinct:2,largest_duration_share:2/3,effective_count:1.8},source_diversity:{distinct:1,largest_duration_share:1,effective_count:1},source_kind_seconds:{interview:12},reviewed_context_seconds:Object.fromEntries(Object.entries(labels).map(([k,vs])=>[k,Object.fromEntries(vs.map(v=>[v,v==="unknown"?12:0]))])),reviewed_phrase_hits:{},provisional_acoustic_hits:{}};
const edges={speech_quality:[.7,.8,.9],clean_background:[.7,.8,.9],overlap:[.01,.025,.05],music:[.01,.025,.05],clipped:[.0001,.0005,.001],bandwidth_hz:[8000,12000,16000]};
const metrics={region:"north-west",schema:"gobshite.reviewed-speech-metrics.v1",clips:3,phone_states:{"reviewed-sequences":1,"transcript-changed":1,unavailable:0,"not-indexed":1},words:3,words_with_phones:2,phone_tokens:3,distinct_symbols:2,symbols:[{symbol:"ə",tokens:2,clips:1},{symbol:"ɹ",tokens:1,clips:1}],omitted_symbols:0,omitted_tokens:0,quality_clips:2,quality_seconds:8,quality_histograms:Object.fromEntries(Object.entries(edges).map(([k,v])=>[k,{edges:v,seconds:[0,2,0,6]}])),phone_boundaries_verified:false,training_authorized:false};
const coverage={policy_sha256:"a".repeat(64),qualification_sha256:"b".repeat(64),as_of_utc:"2027-01-01T00:00:00+00:00",indexed_approved:3,unindexed_approved:0,scanned_indexed:3,unscanned_indexed:0,truncated:false,categories:{counted:3,stale:0,other:0,unassigned:0},regions:[region],acoustic_matches_verified:false,live_export_checks_performed:false,target_coverage:{state:"not-bound",targets_sha256:"c".repeat(64),regions:[]},reviewed_speech_metrics:[metrics]};
const snapshot={schema,decisions:{approved:3,pending:0,rejected:0},coverage_state:"available",coverage,export_authorized:false,training_authorized:false};
const withMetric=changes=>({...snapshot,coverage:{...coverage,reviewed_speech_metrics:[{...metrics,...changes}]}});
test("accept reviewed sequences and duration-weighted intervals with explicit missing entries",()=>{
 assert.equal(readOverview(snapshot),snapshot);
 const legacy={...coverage};delete legacy.reviewed_speech_metrics;
 assert.equal(readOverview({...snapshot,coverage:legacy}).coverage,legacy);
});
test("reject claimed verification or inconsistent clip/word counts",()=>{
 for(const change of [{training_authorized:true},{phone_boundaries_verified:true},{clips:2},{phone_states:{...metrics.phone_states,"not-indexed":0}},{words_with_phones:4},{phone_tokens:1},{region:"london"}])assert.throws(()=>readOverview(withMetric(change)));
});
test("phone rows are bounded unique labels and aggregate token accounting",()=>{
 for(const change of [{symbols:[{...metrics.symbols[0],symbol:"bad label"},metrics.symbols[1]]},{symbols:[metrics.symbols[0],metrics.symbols[0]]},{symbols:[{...metrics.symbols[0],clips:2},metrics.symbols[1]]},{omitted_tokens:1},{distinct_symbols:3}])assert.throws(()=>readOverview(withMetric(change)));
});
test("quality histograms preserve exact bin edges and covered duration",()=>{
 for(const change of [{quality_clips:3},{quality_seconds:13},{quality_histograms:{...metrics.quality_histograms,music:{edges:[0,1,2],seconds:[0,2,0,6]}}},{quality_histograms:{...metrics.quality_histograms,music:{edges:edges.music,seconds:[0,2,0,7]}}}])assert.throws(()=>readOverview(withMetric(change)));
});
