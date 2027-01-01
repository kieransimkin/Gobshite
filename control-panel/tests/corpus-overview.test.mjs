import {test} from "node:test";
import assert from "node:assert/strict";
import {readOverview,duration,label} from "../lib/corpus-overview.mjs";
const schema="gobshite.panel-corpus-overview.v1";
const base={schema,decisions:{approved:10,pending:3,rejected:2},coverage:null,coverage_state:"uninitialized",export_authorized:false,training_authorized:false};
const labels={"conversation-context":["interview","discussion","monologue","narration","spontaneous-dialogue","other","unknown","conflicting"],delivery:["conversational","read","formal","animated","quiet","projected","other","unknown","conflicting"],"recording-conditions":["studio","outdoors","indoor","telephone","remote","other","unknown","conflicting"]};
export function region(id,clips,seconds){
 const diversity={distinct:1,largest_duration_share:1,effective_count:1};
 return {region:id,clips,seconds,speaker_diversity:diversity,source_diversity:diversity,source_kind_seconds:{interview:seconds},
 reviewed_context_seconds:Object.fromEntries(Object.entries(labels).map(([k,vs])=>[k,Object.fromEntries(vs.map(v=>[v,v==="unknown"?seconds:0]))])),
 reviewed_phrase_hits:{"phrase-one":clips},provisional_acoustic_hits:{"phones-one":1}};
}
export const snapshot={...base,coverage_state:"available",coverage:{policy_sha256:"a".repeat(64),qualification_sha256:"b".repeat(64),as_of_utc:"2027-01-01T00:00:00+00:00",indexed_approved:9,unindexed_approved:1,scanned_indexed:8,unscanned_indexed:1,truncated:true,categories:{counted:5,stale:1,other:1,unassigned:1},regions:[region("north-west",3,120),region("london",2,70)],acoustic_matches_verified:false,live_export_checks_performed:false}};
const withCoverage=change=>({...snapshot,coverage:{...snapshot.coverage,...change}});
const withRegion=change=>withCoverage({regions:[{...snapshot.coverage.regions[0],...change},snapshot.coverage.regions[1]]});
test("unavailable coverage is distinct from available empty coverage",()=>{
 for(const state of ["legacy-registry","uninitialized","stale-policy"])assert.equal(readOverview({...base,coverage_state:state}).coverage,null);
 const empty={...snapshot,decisions:{approved:0,pending:0,rejected:0},coverage:{...snapshot.coverage,indexed_approved:0,unindexed_approved:0,scanned_indexed:0,unscanned_indexed:0,truncated:false,categories:{counted:0,stale:0,other:0,unassigned:0},regions:[]}};
 assert.equal(readOverview(empty),empty);assert.throws(()=>readOverview({...base,coverage_state:"available"}));
});
test("accept bounded partial snapshot and reject inconsistent accounting",()=>{
 assert.equal(readOverview(snapshot),snapshot);
 for(const changes of [{indexed_approved:8},{scanned_indexed:9},{truncated:false},{unindexed_approved:-1},{categories:{...snapshot.coverage.categories,stale:0}},{regions:[]}])assert.throws(()=>readOverview(withCoverage(changes)));
});
test("reject unsafe authorization, unknown properties and invalid digests",()=>{
 for(const changes of [{export_authorized:true},{training_authorized:true},{identity:"private"},{decisions:{approved:10,pending:3,rejected:-1}}])assert.throws(()=>readOverview({...snapshot,...changes}));
 for(const changes of [{live_export_checks_performed:true},{acoustic_matches_verified:true},{policy_sha256:"a".repeat(64)+"\n"},{as_of_utc:"unknown"}])assert.throws(()=>readOverview(withCoverage(changes)));
});
test("reject inconsistent regional duration, concentration and duplicated identities",()=>{
 for(const changes of [{seconds:181},{seconds:NaN},{region:"north west"},{speaker_diversity:{distinct:4,effective_count:1,largest_duration_share:1}},{source_kind_seconds:{interview:121}},{source_kind_seconds:{private:120}},{reviewed_context_seconds:{}}])assert.throws(()=>readOverview(withRegion(changes)));
 assert.throws(()=>readOverview(withCoverage({regions:[snapshot.coverage.regions[0],snapshot.coverage.regions[0]]})));
});
test("target hits are positive bounded counts and context durations sum",()=>{
 for(const changes of [{reviewed_phrase_hits:{phrase:0}},{provisional_acoustic_hits:{phones:4}},{reviewed_phrase_hits:{"bad id":1}},{reviewed_context_seconds:{...snapshot.coverage.regions[0].reviewed_context_seconds,delivery:{unknown:120}}}])assert.throws(()=>readOverview(withRegion(changes)));
 assert.equal(duration(120),"2.0 min");assert.equal(duration(0),"0 s");assert.equal(label("north-west"),"North West");
});
