import {test,expect} from "@playwright/test";

test("coverage workspace refresh, regional drilldown and unavailable states",async({page},info)=>{
 const token="fixture".repeat(7),schema="gobshite.panel-corpus-overview.v1";
 const labels={"conversation-context":["interview","discussion","monologue","narration","spontaneous-dialogue","other","unknown","conflicting"],
  delivery:["conversational","read","formal","animated","quiet","projected","other","unknown","conflicting"],
  "recording-conditions":["studio","outdoors","indoor","telephone","remote","other","unknown","conflicting"]};
 function region(id:string,clips:number,seconds:number){
  const diversity={distinct:1,largest_duration_share:1,effective_count:1};
  return {region:id,clips,seconds,speaker_diversity:diversity,source_diversity:diversity,source_kind_seconds:{interview:seconds},
   reviewed_context_seconds:Object.fromEntries(Object.entries(labels).map(([k,vs])=>[k,Object.fromEntries(vs.map(v=>[v,v==="unknown"?seconds:0]))])),
   reviewed_phrase_hits:{"phrase-one":clips},provisional_acoustic_hits:{"phones-one":1}};
 }
 const targetRows=[{region:"north-west",targets:[{id:"phrase-one",kind:"phrase",count_basis:"reviewed-transcript",target_clips:4,observed_clips:3,shortfall_clips:null},{id:"phones-one",kind:"phones",count_basis:"provisional-acoustic",target_clips:3,observed_clips:1,shortfall_clips:null}]},
  {region:"london",targets:[{id:"phrase-one",kind:"phrase",count_basis:"reviewed-transcript",target_clips:4,observed_clips:2,shortfall_clips:null},{id:"phones-one",kind:"phones",count_basis:"provisional-acoustic",target_clips:3,observed_clips:1,shortfall_clips:null}]},
  {region:"south-east",targets:[{id:"unheard",kind:"pitch-rise",count_basis:"provisional-acoustic",target_clips:5,observed_clips:0,shortfall_clips:null}]}];
 const snapshot={schema,decisions:{approved:10,pending:3,rejected:2},coverage_state:"available",export_authorized:false,training_authorized:false,
  coverage:{policy_sha256:"a".repeat(64),qualification_sha256:"b".repeat(64),as_of_utc:"2027-01-01T00:00:00+00:00",
   indexed_approved:9,unindexed_approved:1,scanned_indexed:8,unscanned_indexed:1,truncated:true,
   categories:{counted:5,stale:1,other:1,unassigned:1},regions:[region("north-west",3,120),region("london",2,70)],
   acoustic_matches_verified:false,live_export_checks_performed:false,target_coverage:{state:"partial",targets_sha256:"f".repeat(64),regions:targetRows}}};
 let mode:string="available",calls=0;
 await page.route("**/api/review",async route=>{
  expect(route.request().headers().authorization).toBe("Bearer "+token);
  const req=route.request().postDataJSON();
  if(req.operation==="list")return route.fulfill({json:{rows:[],next_after:null,scanned:0,scan_truncated:false}});
  expect(req).toEqual({operation:"corpus-overview"});calls++;
  if(mode==="error")return route.fulfill({status:503,json:{error:"unavailable"}});
  if(mode==="invalid")return route.fulfill({json:{...snapshot,training_authorized:true}});
  if(mode==="complete")return route.fulfill({json:{...snapshot,coverage:{...snapshot.coverage,indexed_approved:10,unindexed_approved:0,scanned_indexed:10,unscanned_indexed:0,truncated:false,categories:{counted:5,stale:4,other:0,unassigned:1},target_coverage:{...snapshot.coverage.target_coverage,state:"available",regions:targetRows.map(r=>({...r,targets:r.targets.map(t=>({...t,shortfall_clips:Math.max(0,t.target_clips-t.observed_clips)}))}))}}}});
  if(mode==="unbound")return route.fulfill({json:{...snapshot,coverage:{...snapshot.coverage,target_coverage:{state:"not-bound",targets_sha256:"f".repeat(64),regions:[]}}}});
  if(mode==="uninitialized")return route.fulfill({json:{...snapshot,coverage_state:"uninitialized",coverage:null}});
  return route.fulfill({json:snapshot});
 });
 await page.goto("/");
 await page.getByLabel("Access token").fill(token);
 await page.getByRole("button",{name:"Unlock review queue"}).click();
 await page.getByRole("button",{name:"Coverage dashboard"}).click();
 const view=page.getByRole("region",{name:"Corpus coverage dashboard"}),refresh=view.getByRole("button",{name:"Refresh overview"});
 await expect(view.getByRole("heading",{name:"Partial coverage snapshot"})).toBeVisible();
 await expect(view.getByLabel("Region",{exact:true})).toHaveValue("north-west");
 await view.getByRole("button",{name:"London",exact:true}).click();
 await expect(view.getByLabel("Region",{exact:true})).toHaveValue("london");
 await expect(view.getByRole("heading",{name:"Reviewed phrase hits"})).toBeVisible();
 await expect(view.getByRole("heading",{name:"Provisional acoustic hits"})).toBeVisible();
 const targets=view.getByRole("region",{name:"Collection target coverage"});
 await expect(targets.getByRole("cell",{name:"Unknown",exact:true})).toHaveCount(5);
 await view.screenshot({path:info.outputPath("corpus-coverage-dashboard.png"),animations:"disabled"});
 mode="complete";await refresh.click();
 await expect(targets.getByText("Complete cached scan",{exact:false})).toBeVisible();
 await expect(targets.getByRole("row").filter({hasText:"unheard"}).getByRole("cell",{name:"5",exact:true})).toBeVisible();
 await targets.screenshot({path:info.outputPath("collection-target-inventory.png"),animations:"disabled"});
 mode="unbound";await refresh.click();
 await expect(targets.getByText("Target inventory not yet bound.",{exact:false})).toBeVisible();
 mode="available";
 await refresh.click();
 await expect(view.getByLabel("Region",{exact:true})).toHaveValue("london");
 mode="uninitialized";await refresh.click();
 await expect(view.getByText("Missing coverage is not measured zero.")).toBeVisible();
 await expect(view.getByRole("heading",{name:"Regional duration"})).toHaveCount(0);
 mode="invalid";await refresh.click();
 await expect(view.getByRole("alert")).toBeVisible();
 await expect(view.getByText("Approved decisions",{exact:true})).toHaveCount(0);
 mode="error";await refresh.click();
 await expect(view.getByRole("alert")).toBeVisible();
 mode="available";await refresh.click();
 await expect(view.getByRole("heading",{name:"Partial coverage snapshot"})).toBeVisible();
 expect(calls).toBe(8);
 await page.getByRole("button",{name:"Recording review",exact:true}).click();
 await expect(view).toHaveCount(0);
});
