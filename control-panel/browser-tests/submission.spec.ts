import {test,expect} from "@playwright/test";

for(const committed of [false,true])test("recover "+(committed?"committed":"reserved")+" submission after reload",async({page},info)=>{
  const token="fixture".repeat(7),frames=48000;
  const position={sample_rate:48000,native_frames:[100000,148000],start_ms_floor:2083,end_ms_ceil:3084,
    approximate_seek_url:"https://youtu.be/abcdefghijk?t=2"};
  const item={id:"a".repeat(64),prepared_sha256:"b".repeat(64),observation_sha256:"c".repeat(64),video_id:"abcdefghijk",
    source_position:position,priority:[false,0,false,0,0]};
  const target={item:item.id,prepared_pin:item.prepared_sha256,observation_pin:item.observation_sha256};
  const ref={...target,decision_pin:"d".repeat(64)};
  const binding={item_id:item.id,prepared_sha256:item.prepared_sha256,observation_sha256:item.observation_sha256,frames,source_start:100000};
  const transcript={draft_sha256:"1".repeat(64),record:{schema:"gobshite.youtube-transcript-draft.v1",binding,revision:1,
    rows:[{text:"word",start:"100",end:"10000"}],human_confirmation_declared:true,training_authorized:false}};
  const acoustic={draft_sha256:"2".repeat(64),record:{schema:"gobshite.youtube-acoustic-draft.v1",binding,revision:1,
    intervals:[{start:0,end:frames,background:"clean",overlap:"absent",music:"absent",clipping:"not-audible",clarity:"clear"}],
    human_confirmation_declared:true,training_authorized:false}};
  const detail={video_title:"Synthetic pending submission",source_position:position,sample_rate:48000,channels:1,frames,
    waveform:Array.from({length:64},()=>[-.2,.2]),words:[{text:"word",start:100100,end:110000,confidence:.9}],
    asr_flags:[],origin_claims:[],observation_sha256:item.observation_sha256,quality_status:"estimated",accent_status:"unavailable",accent_hypothesis:null};
  const receipt={schema:"gobshite.youtube-review-disposition.v1",item_id:item.id,prepared_sha256:item.prepared_sha256,
    request:{action:"stage",evidence_sha256:item.observation_sha256,inputs_sha256:"e".repeat(64),reason:null},
    outcome:"staged",corpus_ids:["f".repeat(64)],recorded_utc:"2026-12-31T00:00:00+00:00",training_authorized:false};
  let state="provisioned",submits=0,opened=0,changed=false;
  await page.route("**/api/review",async route=>{
    expect(route.request().headers().authorization).toBe("Bearer "+token);
    const req=route.request().postDataJSON();
    switch(req.operation){
      case "list":return route.fulfill({json:{rows:state==="staged"?[]:[item],next_after:null,scanned:1,scan_truncated:false}});
      case "detail":opened++;return route.fulfill({json:detail});
      case "draft-load":return route.fulfill({json:{draft:transcript}});
      case "acoustic-load":return route.fulfill({json:{draft:acoustic}});
      case "review-readiness":return route.fulfill({json:{schema:"gobshite.youtube-review-readiness.v1",binding,
        transcript:{sha256:transcript.draft_sha256,revision:1,confirmed:true},acoustic:{sha256:acoustic.draft_sha256,revision:1,confirmed:true},
        phonetic:{sha256:"3".repeat(64),revision:1,confirmed:true},word_span:[100,10000],word_count:1,word_span_frames:9900,
        acoustic_interval_count:1,acoustic_complete_count:1,assessed_word_span_frames:9900,clear_word_span_frames:9900,
        phonetic_word_count:1,uncertain_word_count:0,phonetic_gap_frames:0,draft_blockers:[],
        external_checks_not_performed:["independent-alignment-and-speaker-turns","calibrated-quality-and-bandwidth","detector-coverage-and-vetoes","held-out-pipeline-qualification","source-group-independence","active-corpus-grant-and-consent","host-staging-inputs"],
        draft_checks_clear:true,submission_authorized:false,training_authorized:false}});
      case "stage-status":
        expect(req).toEqual({operation:"stage-status",...target});
        return route.fulfill({json:{state,decision_sha256:changed?"9".repeat(64):ref.decision_pin,receipt:state==="staged"?receipt:null,training_authorized:false}});
      case "stage-submit":
        expect(req).toEqual({operation:"stage-submit",...ref});
        submits++;
        if(submits===1){state=committed?"staged":"retry";return route.fulfill({status:503,json:{error:"lost response"}});}
        state="staged";
        return route.fulfill({json:{decision_sha256:ref.decision_pin,receipt,training_authorized:false}});
      default:return route.abort();
    }
  });
  async function login(){await page.getByLabel("Access token").fill(token);await page.getByRole("button",{name:"Unlock review queue"}).click();}
  await page.goto("/");await login();await page.locator(".candidate").click();
  const controls=page.getByRole("region",{name:"Submit reviewed recording"});
  const submit=controls.getByRole("button",{name:"Submit to pending corpus"});
  await expect(submit).toBeEnabled();
  page.once("dialog",dialog=>dialog.dismiss());await submit.click();expect(submits).toBe(0);
  page.once("dialog",dialog=>dialog.accept());await submit.click();
  await expect(page.locator('[role="alert"].notice')).toContainText("Submission not confirmed");
  await expect(controls.getByText("Submission outcome unresolved.",{exact:false})).toBeVisible();
  expect(await page.evaluate(()=>JSON.parse(sessionStorage.getItem("gobshite.pending-stage.v1")!))).toEqual(ref);
  await page.reload();await login();
  await expect(controls.getByText("Submission outcome unresolved.",{exact:false})).toBeVisible();
  const retry=controls.getByRole("button",{name:"Retry same submission"});
  await expect(retry).toBeDisabled();
  changed=true;await controls.getByRole("button",{name:"Check submission status"}).click();
  await expect(controls.getByText("Submission status unavailable or changed.",{exact:false})).toBeVisible();
  await expect(retry).toBeDisabled();changed=false;
  await controls.getByRole("button",{name:"Check submission status"}).click();
  if(!committed){
    await expect(retry).toBeEnabled();
    await controls.screenshot({path:info.outputPath("stage-recovery.png"),animations:"disabled"});
    page.once("dialog",dialog=>dialog.accept());await retry.click();
  }
  await expect(page.getByRole("status")).toContainText("1 clip(s) staged for final corpus review");
  await expect(page.getByRole("region",{name:"Pending corpus receipt"})).toContainText(receipt.corpus_ids[0]);
  expect(await page.evaluate(()=>sessionStorage.getItem("gobshite.pending-stage.v1"))).toBeNull();
  expect(opened).toBe(1);expect(submits).toBe(committed?1:2);
});
