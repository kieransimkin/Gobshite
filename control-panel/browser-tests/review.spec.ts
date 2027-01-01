import { test, expect } from "@playwright/test";

test("synthetic queue, detail and native player render", async ({ page }, info) => {
  const token = "fixture".repeat(7);
  const position = { sample_rate:48000,native_frames:[6480000,7056000],start_ms_floor:135000,end_ms_ceil:147000,
    approximate_seek_url:"https://youtu.be/abcdefghijk?t=135",local_presentation:{status:"verified-local"} };
  const item = { id:"a".repeat(64),video_id:"abcdefghijk",prepared_sha256:"b".repeat(64),observation_sha256:"c".repeat(64),source_position:position,priority:[false,0,false,-12,6480000] };
  const detail = { video_title:"Synthetic street interview — Liverpool",source_position:position,sample_rate:48000,channels:1,frames:576000,
    waveform:Array.from({length:256},(_,i)=>{const a=.14+.62*Math.abs(Math.sin(i*.19)*Math.cos(i*.73));return [-a,a*.9]}),
    words:"This is synthetic ordinary speech for the review panel test".split(" ").map((text,i)=>({text,start:6480000+i*30000,end:6480000+(i+1)*30000,confidence:.95})),
    asr_flags:[],origin_claims:[{claim_kind:"self-reported-origin",place:"Liverpool",basis:"elicited-short-answer",utterance_ms:[128000,129000],question_ms:[126000,127000]}],
    observation_sha256:"c".repeat(64),quality_status:"estimated",accent_status:"hypothesis-scored",accent_hypothesis:{dialect:"scouse",speech_score:.95,accent_score:.83} };
  // Synthetic tone only; not a captured voice. Intercepted backend for frontend visual evidence.
  const wav = Buffer.alloc(44+576000*2);
  wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);
  wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(48000,24);
  wav.writeUInt32LE(96000,28);wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(wav.length-44,40);
  let dismissed = false;
  let attempts = 0;
  let saveAttempts = 0;
  type DraftRow = {text:string;start:string;end:string};
  function makeDraft(rows: DraftRow[], confirmed: boolean, revision: number) {
    return {draft_sha256:String(revision).repeat(64),record:{schema:"gobshite.youtube-transcript-draft.v1",
      binding:{item_id:item.id,prepared_sha256:item.prepared_sha256,observation_sha256:detail.observation_sha256,
        frames:detail.frames,source_start:position.native_frames[0]},revision,rows,
      human_confirmation_declared:confirmed,training_authorized:false}};
  }
  let saved: ReturnType<typeof makeDraft> | null = null;
  let acousticAttempts=0;
  let readinessFault:"none"|"mismatch"|"unavailable"="none";
  const acousticRow={start:100,end:1000,background:"clean",overlap:"uncertain",music:"absent",clipping:"not-audible",clarity:"clear"};
  const acousticReceipt={draft_sha256:"e".repeat(64),record:{schema:"gobshite.youtube-acoustic-draft.v1",
    binding:{item_id:item.id,prepared_sha256:item.prepared_sha256,observation_sha256:detail.observation_sha256,
      frames:detail.frames,source_start:position.native_frames[0]},revision:1,intervals:[acousticRow],
    human_confirmation_declared:true,training_authorized:false}};
  let acousticSaved: typeof acousticReceipt | null=null;
  await page.route("**/api/review", async route => {
    expect(route.request().headers().authorization).toBe("Bearer "+token);
    const req = route.request().postDataJSON();
    if(req.operation==="list") await route.fulfill({json:{rows:dismissed?[]:[item],next_after:null,scanned:1,scan_truncated:false}});
    else if(req.operation==="stage-status") await route.fulfill({json:{state:"not-provisioned",decision_sha256:null,receipt:null,training_authorized:false}});
    else if(req.operation==="detail") await route.fulfill({json:detail});
    else if(req.operation==="audio") await route.fulfill({body:wav,contentType:"audio/wav"});
    else if(req.operation==="draft-load") {
      expect(req).toEqual({operation:"draft-load",item:item.id,prepared_pin:item.prepared_sha256,observation_pin:detail.observation_sha256});
      await route.fulfill({json:{draft:saved}});
    } else if(req.operation==="draft-save") {
      expect(req).toEqual({operation:"draft-save",item:item.id,prepared_pin:item.prepared_sha256,observation_pin:detail.observation_sha256,
        rows:[{text:"Corrected",start:"100",end:"1000"},{text:"words",start:"1000",end:"2000"}],confirmed:false,expected_sha256:null});
      saveAttempts++;
      if (!saved) saved=makeDraft(req.rows,req.confirmed,1);
      // Simulate a committed save whose response was lost.
      if(saveAttempts===1) await route.fulfill({status:503,json:{error:"unavailable"}});
      else await route.fulfill({json:{draft:saved}});
    } else if(req.operation==="acoustic-load") {
      expect(req).toEqual({operation:"acoustic-load",item:item.id,prepared_pin:item.prepared_sha256,observation_pin:detail.observation_sha256});
      await route.fulfill({json:{draft:acousticSaved}});
    } else if(req.operation==="acoustic-save") {
      expect(req).toEqual({operation:"acoustic-save",item:item.id,prepared_pin:item.prepared_sha256,observation_pin:detail.observation_sha256,
        intervals:[acousticRow],confirmed:true,expected_sha256:null});
      acousticSaved=acousticReceipt;
      acousticAttempts++;
      if(acousticAttempts===1) await route.fulfill({status:503,json:{error:"unavailable"}});
      else await route.fulfill({json:{draft:acousticSaved}});
    } else if(req.operation==="review-readiness") {
      expect(req).toEqual({operation:"review-readiness",item:item.id,prepared_pin:item.prepared_sha256,observation_pin:detail.observation_sha256});
      if(readinessFault==="unavailable"){await route.fulfill({status:503,json:{error:"unavailable"}});return;}
      const draft_blockers=["transcript-unconfirmed",...(!acousticSaved?["acoustic-unconfirmed"]:[]),"phonetic-unconfirmed"];
      await route.fulfill({json:{schema:"gobshite.youtube-review-readiness.v1",binding:acousticReceipt.record.binding,
        transcript:saved?{sha256:saved.draft_sha256,revision:readinessFault==="mismatch"?2:1,confirmed:false}:null,
        acoustic:acousticSaved?{sha256:acousticSaved.draft_sha256,revision:1,confirmed:true}:null,phonetic:null,
        word_span:null,word_count:0,word_span_frames:0,acoustic_interval_count:acousticSaved?1:0,
        acoustic_complete_count:acousticSaved?1:0,assessed_word_span_frames:0,clear_word_span_frames:0,
        phonetic_word_count:0,uncertain_word_count:0,phonetic_gap_frames:0,draft_blockers,
        external_checks_not_performed:["independent-alignment-and-speaker-turns","calibrated-quality-and-bandwidth","detector-coverage-and-vetoes","held-out-pipeline-qualification","source-group-independence","active-corpus-grant-and-consent","host-staging-inputs"],draft_checks_clear:false,submission_authorized:false,training_authorized:false}});
    } else if(req.operation==="dismiss") {
      expect(req).toEqual({operation:"dismiss",item:item.id,prepared_pin:item.prepared_sha256,observation_pin:detail.observation_sha256,reason:"quality"});
      attempts++;
      if(attempts===1) await route.fulfill({status:503,json:{error:"unavailable"}});
      else if(attempts===2) await route.fulfill({json:{outcome:"dismissed"}});
      else {
        dismissed=true;
        await route.fulfill({json:{schema:"gobshite.youtube-review-disposition.v1",item_id:item.id,prepared_sha256:item.prepared_sha256,
          outcome:"dismissed",training_authorized:false,corpus_ids:[],request:{action:"dismiss",evidence_sha256:detail.observation_sha256,inputs_sha256:null,reason:"quality"}}});
      }
    } else await route.abort();
  });
  await page.goto("/");
  await page.getByLabel("Access token").fill(token);
  await page.getByRole("button",{name:"Unlock review queue"}).click();
  await page.getByRole("button",{name:/Origin \/ upbringing.*12.0s/}).click();
  await expect(page.getByRole("heading",{name:detail.video_title})).toBeVisible();
  const readiness=page.getByRole("region",{name:"Review readiness"});
  await expect(readiness.getByText("Outstanding draft checks (3)")).toBeVisible();
  await page.getByRole("button",{name:"Load private audio"}).click();
  await expect(page.getByLabel("Full candidate audio")).toBeVisible();
  await expect(page.getByText("Original video player alignment is not verified.",{exact:false})).toBeVisible();
  const start=page.getByLabel("Start frame",{exact:true}), end=page.getByLabel("End frame (exclusive)",{exact:true});
  const play=page.getByRole("button",{name:"Play selection"});
  await start.fill("48001"); await end.fill("96003");
  await expect(page.getByText("Source frames [6528001, 6576003) · 48002 frames",{exact:false})).toBeVisible();
  await play.click();
  const preview=page.getByLabel("Selection audio preview");
  await expect(preview).toBeVisible();
  const bytes=await preview.evaluate(async (el: HTMLAudioElement)=>{
    const b=await (await fetch(el.src)).arrayBuffer();
    return {size:b.byteLength,rate:new DataView(b).getUint32(24,true),data:new DataView(b).getUint32(40,true)};
  });
  expect(bytes).toEqual({size:44+48002*2,rate:48000,data:48002*2});
  await page.screenshot({path:info.outputPath("speech-review-trim.png"),fullPage:true,animations:"disabled"});
  await start.fill("96003"); await expect(play).toBeDisabled(); await expect(preview).toBeHidden();
  await page.getByRole("button",{name:"Reset selection"}).click();
  const waveform=page.getByRole("img",{name:/Native PCM waveform envelope/});
  const rect=await waveform.boundingBox();
  if(!rect) throw Error("Waveform not visible");
  await page.mouse.move(rect.x+rect.width*.25,rect.y+rect.height/2);
  await page.mouse.down(); await page.mouse.move(rect.x+rect.width*.75,rect.y+rect.height/2,{steps:5}); await page.mouse.up();
  const a=Number(await start.inputValue()), b=Number(await end.inputValue());
  expect(Math.abs(a-144000)).toBeLessThan(3000); expect(Math.abs(b-432000)).toBeLessThan(3000);
  await page.getByRole("button",{name:"Reset selection"}).click();
  await expect(start).toHaveValue("0"); await expect(end).toHaveValue("576000");
  await page.screenshot({path:info.outputPath("speech-review-synthetic.png"),fullPage:true,animations:"disabled"});
  const draft=page.getByRole("region",{name:"Corrected transcript & word alignment"});
  const activeDraftWord=(n:number)=>draft.getByLabel("Word "+n,{exact:true}).and(draft.locator("input:enabled"));
  await draft.getByRole("button",{name:"Copy ASR text only"}).click();
  await expect(draft.getByLabel("Word 1",{exact:true})).toHaveValue("This");
  await expect(draft.getByLabel("Start 1",{exact:true})).toHaveValue("");
  await expect(draft.getByLabel("End 1",{exact:true})).toHaveValue("");
  await draft.getByRole("button",{name:"Clear draft"}).click();
  await draft.getByLabel("Word 1",{exact:true}).fill("Corrected");
  await start.fill("100"); await end.fill("1000");
  await draft.getByRole("button",{name:"Apply waveform range to word 1"}).click();
  await expect(draft.getByLabel("Start 1",{exact:true})).toHaveValue("100");
  await expect(draft.getByLabel("End 1",{exact:true})).toHaveValue("1000");
  await draft.getByRole("button",{name:"Add word"}).click();
  await draft.getByLabel("Word 2",{exact:true}).fill("speech");
  await draft.getByLabel("Start 2",{exact:true}).fill("999");
  await draft.getByLabel("End 2",{exact:true}).fill("2000");
  const checked=draft.getByRole("checkbox");
  await expect(checked).toBeDisabled();
  await expect(draft.getByText("Overlaps preceding word")).toBeVisible();
  await draft.getByLabel("Start 2",{exact:true}).fill("1000");
  await expect(checked).toBeEnabled();
  await checked.check();
  await expect(draft.getByText("Human confirmation declared.",{exact:false})).toBeVisible();
  await page.screenshot({path:info.outputPath("speech-review-transcript-draft.png"),fullPage:true,animations:"disabled"});
  await draft.getByLabel("Word 2",{exact:true}).fill("words");
  await expect(checked).not.toBeChecked();
  await expect(page.getByRole("button",{name:"This",exact:true})).toBeVisible();
  const save=draft.getByRole("button",{name:"Save draft",exact:true});
  await expect(draft.getByText("Unsaved changes",{exact:true})).toBeVisible();
  await save.click();
  await expect(page.locator('[role="alert"].notice')).toContainText("Draft save not confirmed");
  await expect(activeDraftWord(2)).toHaveValue("words");
  await expect(draft.getByText("Unsaved changes",{exact:true})).toBeVisible();
  await save.click();
  await expect(draft.getByText("Saved revision 1",{exact:true})).toBeVisible();
  await expect(save).toBeDisabled();
  expect(saveAttempts).toBe(2);
  await page.screenshot({path:info.outputPath("speech-review-draft-saved.png"),fullPage:true,animations:"disabled"});
  const acoustic=page.getByRole("region",{name:"Acoustic quality assessment"});
  await acoustic.getByRole("button",{name:"Add waveform interval"}).click();
  await expect(acoustic.getByRole("button",{name:"Add waveform interval"})).toBeDisabled();
  await acoustic.getByLabel("Background noise 1",{exact:true}).selectOption("clean");
  await acoustic.getByLabel("Speaker overlap 1",{exact:true}).selectOption("uncertain");
  await acoustic.getByLabel("Music 1",{exact:true}).selectOption("absent");
  await acoustic.getByLabel("Audible clipping 1",{exact:true}).selectOption("not-audible");
  await acoustic.getByLabel("Speech clarity 1",{exact:true}).selectOption("clear");
  await acoustic.getByRole("checkbox").check();
  const saveAcoustic=acoustic.getByRole("button",{name:"Save acoustic draft"});
  await saveAcoustic.click();
  await expect(page.locator('[role="alert"].notice')).toContainText("Acoustic save not confirmed");
  await expect(acoustic.getByText("Unsaved acoustic changes")).toBeVisible();
  await saveAcoustic.click();
  await expect(acoustic.getByText("Saved acoustic revision 1")).toBeVisible();
  expect(acousticAttempts).toBe(2);
  await expect(readiness.getByText("Outstanding draft checks (2)")).toBeVisible();
  await expect(readiness.getByText("Saved review diagnostics only. Submission is not authorized.")).toBeVisible();
  await readiness.screenshot({path:info.outputPath("speech-review-readiness.png"),animations:"disabled"});
  await page.screenshot({path:info.outputPath("speech-review-acoustic-saved.png"),fullPage:true,animations:"disabled"});
  await acoustic.getByLabel("Speech clarity 1",{exact:true}).selectOption("impaired");
  await draft.getByLabel("Word 2",{exact:true}).fill("unsaved");
  await expect(readiness.getByText("Unsaved edits are not included in this snapshot.",{exact:false})).toBeVisible();
  page.once("dialog",dialog=>dialog.dismiss());
  await page.getByRole("button",{name:"Refresh",exact:true}).click();
  await expect(draft.getByLabel("Word 2",{exact:true})).toHaveValue("unsaved");
  page.once("dialog",dialog=>dialog.accept());
  await draft.getByRole("button",{name:"Restore latest saved draft"}).click();
  await expect(activeDraftWord(2)).toHaveValue("words");
  await expect(draft).toHaveCount(1);
  await expect(draft.getByText("Saved revision 1",{exact:true})).toBeVisible();
  await expect(save).toBeDisabled();
  await expect(acoustic.getByLabel("Speech clarity 1",{exact:true})).toHaveValue("impaired");
  await expect(acoustic.getByText("Unsaved acoustic changes")).toBeVisible();
  await draft.getByLabel("Word 2",{exact:true}).fill("still unsaved");
  page.once("dialog",dialog=>dialog.accept());
  await acoustic.getByRole("button",{name:"Restore latest acoustic draft"}).click();
  await expect(acoustic.getByLabel("Speech clarity 1",{exact:true}).and(acoustic.locator("select:enabled"))).toHaveValue("clear");
  await expect(acoustic).toHaveCount(1);
  await expect(draft.getByLabel("Word 2",{exact:true})).toHaveValue("still unsaved");
  page.once("dialog",dialog=>dialog.accept());
  await draft.getByRole("button",{name:"Restore latest saved draft"}).click();
  await expect(activeDraftWord(2)).toHaveValue("words");
  await expect(draft).toHaveCount(1);
  await acoustic.getByRole("button",{name:"Select interval 1 on waveform"}).click();
  await expect(start).toHaveValue("100"); await expect(end).toHaveValue("1000");
  await expect(page.getByLabel("Full candidate audio")).toBeVisible();
  const refreshReadiness=readiness.getByRole("button",{name:"Refresh readiness"});
  readinessFault="mismatch";
  await refreshReadiness.click();
  await expect(readiness.getByText("Saved revisions differ from the loaded editors.",{exact:false})).toBeVisible();
  readinessFault="unavailable";
  await refreshReadiness.click();
  await expect(readiness.getByRole("alert")).toContainText("Readiness unavailable");
  await expect(readiness.getByText("Outstanding draft checks (2)")).toHaveCount(0);
  readinessFault="none";
  await refreshReadiness.click();
  await expect(readiness.getByText("Outstanding draft checks (2)")).toBeVisible();
  const confirm=page.getByRole("button",{name:"Confirm dismissal"});
  const reason=page.getByLabel("Dismissal reason");
  await expect(confirm).toBeDisabled();
  await reason.selectOption("quality");
  await expect(confirm).toBeEnabled();
  await page.getByRole("heading",{name:"Dismiss candidate"}).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("speech-review-dismissal.png"),fullPage:true,animations:"disabled"});
  await confirm.click();
  await expect(page.locator('[role="alert"].notice')).toBeVisible();
  await expect(reason).toBeDisabled();
  await expect(page.getByLabel("Full candidate audio")).toBeVisible();
  await expect(page.getByRole("button",{name:"Refresh",exact:true})).toBeDisabled();
  const retry=page.getByRole("button",{name:"Retry same dismissal"});
  await expect(retry).toBeEnabled();
  await page.screenshot({path:info.outputPath("speech-review-dismissal-retry.png"),fullPage:true,animations:"disabled"});
  await retry.click();
  await expect(page.locator('[role="alert"].notice')).toContainText("receipt could not be verified");
  await expect(page.getByRole("heading",{name:detail.video_title})).toBeVisible();
  await retry.click();
  await expect(page.getByRole("status")).toContainText("Candidate dismissed");
  await expect(page.locator("audio")).toHaveCount(0);
  await expect(page.getByText("0 ready in this page")).toBeVisible();
  await expect(page.getByRole("heading",{name:"Select a candidate"})).toBeVisible();
  expect(attempts).toBe(3);
  await page.getByRole("button",{name:"Refresh",exact:true}).click();
  await expect(page.getByRole("button",{name:/Origin \/ upbringing.*12.0s/})).toHaveCount(0);
  await page.getByRole("button",{name:"Disconnect"}).click();
  await expect(page.getByLabel("Access token")).toBeVisible();
  await expect(page.locator("audio")).toHaveCount(0);
});
