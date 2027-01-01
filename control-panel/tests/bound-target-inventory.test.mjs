import {test} from "node:test";
import assert from "node:assert/strict";
import {readOverview} from "../lib/corpus-overview.mjs";
const schema="gobshite.panel-corpus-overview.v1";
const base={schema,decisions:{approved:10,pending:3,rejected:2},coverage:null,coverage_state:"uninitialized",export_authorized:false,training_authorized:false};
const labels={"conversation-context":["interview","discussion","monologue","narration","spontaneous-dialogue","other","unknown","conflicting"],delivery:["conversational","read","formal","animated","quiet","projected","other","unknown","conflicting"],"recording-conditions":["studio","outdoors","indoor","telephone","remote","other","unknown","conflicting"]};
function region(id,clips,seconds){
 const diversity={distinct:1,largest_duration_share:1,effective_count:1};
 return {region:id,clips,seconds,speaker_diversity:diversity,source_diversity:diversity,source_kind_seconds:{interview:seconds},
 reviewed_context_seconds:Object.fromEntries(Object.entries(labels).map(([k,vs])=>[k,Object.fromEntries(vs.map(v=>[v,v==="unknown"?seconds:0]))])),
 reviewed_phrase_hits:{"phrase-one":clips},provisional_acoustic_hits:{"phones-one":1}};
}
const snapshot={...base,coverage_state:"available",coverage:{policy_sha256:"a".repeat(64),qualification_sha256:"b".repeat(64),as_of_utc:"2027-01-01T00:00:00+00:00",indexed_approved:9,unindexed_approved:1,scanned_indexed:8,unscanned_indexed:1,truncated:true,categories:{counted:5,stale:1,other:1,unassigned:1},regions:[region("north-west",3,120),region("london",2,70)],acoustic_matches_verified:false,live_export_checks_performed:false}};
const pin="f".repeat(64);
const phrase=(n,shortfall)=>({id:"phrase-one",kind:"phrase",count_basis:"reviewed-transcript",target_clips:4,observed_clips:n,shortfall_clips:shortfall});
const phone=(n,shortfall)=>({id:"phones-one",kind:"phones",count_basis:"provisional-acoustic",target_clips:3,observed_clips:n,shortfall_clips:shortfall});
const missing=(shortfall)=>({id:"unheard",kind:"pitch-rise",count_basis:"provisional-acoustic",target_clips:5,observed_clips:0,shortfall_clips:shortfall});
const target=(complete=false)=>({state:complete?"available":"partial",targets_sha256:pin,regions:[
 {region:"north-west",targets:[phrase(3,complete?1:null),phone(1,complete?2:null)]},
 {region:"london",targets:[phrase(2,complete?2:null),phone(1,complete?2:null)]},
 {region:"south-east",targets:[missing(complete?5:null)]}
]});
const project=(t,c={})=>({...snapshot,coverage:{...snapshot.coverage,...c,target_coverage:t}});
const full={indexed_approved:10,unindexed_approved:0,scanned_indexed:10,unscanned_indexed:0,truncated:false,categories:{counted:5,stale:4,other:0,unassigned:1}};
test("legacy and unbound target inventory remains unavailable",()=>{
 assert.equal(readOverview(snapshot),snapshot);
 const unbound=project({state:"not-bound",targets_sha256:pin,regions:[]});
 assert.equal(readOverview(unbound),unbound);
 assert.throws(()=>readOverview(project({...target(),state:"not-bound"})));
});
test("partial scan shows observed counts, never shortfalls",()=>{
 assert.equal(readOverview(project(target())).coverage.target_coverage.regions[2].targets[0].shortfall_clips,null);
 const bad=target();bad.regions[0].targets[0].shortfall_clips=1;
 assert.throws(()=>readOverview(project(bad)));
 assert.throws(()=>readOverview(project(target(true))));
});
test("complete bound scan accounts for zero hits and minima",()=>{
 const complete=project(target(true),full);
 assert.equal(readOverview(complete),complete);
 const wrong=target(true);wrong.regions[2].targets[0].shortfall_clips=0;
 assert.throws(()=>readOverview(project(wrong,full)));
 const mixed={...full,categories:{...full.categories,stale:3,other:1}};
 assert.throws(()=>readOverview(project(target(true),mixed)));
 assert.equal(readOverview(project(target(),mixed)).coverage.target_coverage.state,"partial");
});
test("reject wrong basis, missing targets, wrong counts and duplicates",()=>{
 for(const change of [{kind:"phones"},{observed_clips:2},{target_clips:101},{count_basis:"provisional-acoustic"}]){
  const bad=target();Object.assign(bad.regions[0].targets[0],change);
  assert.throws(()=>readOverview(project(bad)));
 }
 const omitted=target();omitted.regions[0].targets.pop();
 assert.throws(()=>readOverview(project(omitted)));
 const duplicate=target();duplicate.regions.push(duplicate.regions[0]);
 assert.throws(()=>readOverview(project(duplicate)));
});
