import {test,expect} from "@playwright/test";
import {createHash} from "node:crypto";
import {reviewReference,CHECKS} from "../lib/final-review.mjs";

for(const committed of [true,false])test("recover final corpus approval "+(committed?"after commit":"before commit"),async({page},info)=>{
  const token="fixture".repeat(7),schema="gobshite.panel-pending-corpus.v1",decisionSchema="gobshite.panel-corpus-decision.v1";
  const id="a".repeat(64),pcm=Buffer.alloc(16000),wav=Buffer.alloc(44+pcm.length);
  wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);wav.writeUInt32LE(16,16);
  wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(8000,24);wav.writeUInt32LE(16000,28);
  wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(pcm.length,40);pcm.copy(wav,44);
  const detail={schema,clip_id:id,decision:"pending",training_authorized:false,final_review_required:true,export_authorized:false,
    audio:{sample_rate:8000,channels:1,frames:8000,source_frames:[1000,9000],pcm_sha256:createHash("sha256").update(pcm).digest("hex")},
    transcript:"Hello there",words:[{text:"Hello",start:1000,end:4000,confidence:.99,phones:["h","ə"]},{text:"there",start:5000,end:8000,confidence:.98,phones:["ð","ɛː"]}],
    quality_intervals:[{start:900,end:9100,speech_quality:.95,clean_background:.96,overlap:0,music:0,clipped:0,bandwidth_hz:4000,aligned:true}],
    origin:{source_id:"fixture",source_kind:"interview",publisher:"Synthetic source",received_utc:"2026-12-31T00:00:00+00:00",capture_receipt_sha256:"b".repeat(64)},
    context_inventory:[],qualification_sha256:"c".repeat(64),pipeline_sha256:"d".repeat(64)};
  const review={speaker:"speaker-fixture",dialect:"Scouse",transcript:"Hello there",evidence:"Synthetic private review evidence reference",
    checks:Object.fromEntries(Object.keys(CHECKS).map(k=>[k,true]))};
  const reference=await reviewReference(id,"approved",review);
  const receipt={...reference,schema:decisionSchema,review_sha256:"e".repeat(64),reviewed_utc:"2026-12-31T00:00:00+00:00",training_authorized:false,export_authorized:false};
  let decided=false,attempts=0;
  await page.route("**/api/review",async route=>{
    expect(route.request().headers().authorization).toBe("Bearer "+token);
    const req=route.request().postDataJSON();
    switch(req.operation){
      case "list":return route.fulfill({json:{rows:[],next_after:null,scanned:0,scan_truncated:false}});
      case "corpus-list":return route.fulfill({json:{schema,clip_ids:decided?[]:[id],next_after:null,training_authorized:false}});
      case "corpus-detail":return route.fulfill(decided?{status:403,json:{error:"terminal"}}:{json:detail});
      case "corpus-audio":return route.fulfill({body:wav,contentType:"audio/wav"});
      case "corpus-review-status":
        expect(req).toEqual({operation:"corpus-review-status",clip_id:id});
        return route.fulfill({json:{schema:decisionSchema,clip_id:id,decision:decided?"approved":"pending",receipt:decided?receipt:null,training_authorized:false,export_authorized:false}});
      case "corpus-review":
        expect(req).toEqual({operation:"corpus-review",clip_id:id,decision:"approved",...review});
        attempts++;
        if(attempts===1){decided=committed;return route.fulfill({status:503,json:{error:"lost response"}});}
        decided=true;return route.fulfill({json:receipt});
      default:return route.abort();
    }
  });
  async function login(){
    await page.getByLabel("Access token").fill(token);
    await page.getByRole("button",{name:"Unlock review queue"}).click();
    await page.getByRole("button",{name:"Pending corpus",exact:true}).click();
  }
  const form=page.getByRole("region",{name:"Final corpus review"});
  async function fill(evidence=review.evidence){
    await form.getByLabel("Pseudonymous speaker ID").fill(review.speaker);
    await form.getByLabel("Reviewed dialect").fill(review.dialect);
    await form.locator("textarea").first().fill(review.transcript);
    await form.getByLabel("Private evidence reference").fill(evidence);
    for(const check of Object.values(CHECKS))await form.getByRole("checkbox",{name:check,exact:true}).check();
  }
  await page.goto("/");await login();
  await page.getByRole("button",{name:"Inspect clip "+id}).click();
  await expect(form.getByRole("button",{name:"Approve clip"})).toBeDisabled();
  await page.getByRole("button",{name:"Load verified clip audio"}).click();
  await expect(page.getByLabel("Pending clip audio")).toBeVisible();
  await fill();
  await form.screenshot({path:info.outputPath("final-review.png"),animations:"disabled"});
  page.once("dialog",dialog=>dialog.dismiss());
  await form.getByRole("button",{name:"Approve clip"}).click();
  await expect(form.getByRole("button",{name:"Approve clip"})).toBeEnabled();
  expect(attempts).toBe(0);
  page.once("dialog",dialog=>dialog.accept());
  await form.getByRole("button",{name:"Approve clip"}).click();
  await expect(page.locator('[role="alert"].notice')).toContainText("Decision not confirmed");
  expect(await page.evaluate(()=>JSON.parse(sessionStorage.getItem("gobshite.final-corpus-review.v1")!))).toEqual(reference);
  page.once("dialog",dialog=>dialog.accept());
  await page.reload();await login();
  if(!committed){
    await expect(form.getByRole("button",{name:"Retry original approval"})).toBeVisible();
    await fill("Different synthetic evidence reference");
    await form.getByRole("button",{name:"Retry original approval"}).click();
    await expect(page.locator('[role="alert"].notice')).toContainText("inputs differ");
    expect(attempts).toBe(1);
    await fill();
    page.once("dialog",dialog=>dialog.accept());
    await form.getByRole("button",{name:"Retry original approval"}).click();
  }
  await expect(page.getByRole("region",{name:"Final corpus decision receipt"})).toContainText("Clip approved");
  await expect(page.getByRole("region",{name:"Final corpus decision receipt"})).toContainText(receipt.review_sha256);
  expect(attempts).toBe(committed?1:2);
  expect(await page.evaluate(()=>sessionStorage.getItem("gobshite.final-corpus-review.v1"))).toBeNull();
  await expect(page.getByLabel("Pending clip audio")).toHaveCount(0);
});
