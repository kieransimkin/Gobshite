import { test, expect } from "@playwright/test";
import { createHash } from "node:crypto";
import { mkdir } from "node:fs/promises";

test("independent DECTE waveform annotation and exact retry", async ({page}, info) => {
  const rate=16000,frames=rate*5,start=320000,pin="a".repeat(64);
  const wav=Buffer.alloc(44+frames*2);
  wav.write("RIFF");wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);wav.writeUInt32LE(16,16);
  wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(rate,24);wav.writeUInt32LE(rate*2,28);
  wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(frames*2,40);
  for(let i=0;i<frames;i++)wav.writeInt16LE(Math.round(10000*Math.sin(i/rate*2*Math.PI*200)*Math.sin(i/rate*Math.PI*2)**4),44+i*2);
  const step=Math.ceil(frames/512),waveform:number[][]=[];
  for(let a=0;a<frames;a+=step){const samples=[];for(let i=a;i<Math.min(frames,a+step);i++)samples.push(wav.readInt16LE(44+i*2)/32768);waveform.push([Math.min(...samples),Math.max(...samples)]);}
  const task={package_sha256:pin,wav_sha256:createHash("sha256").update(wav).digest("hex"),rate,channels:1,start,end:start+frames,frames,training_authorized:false};
  const submissions:unknown[]=[];
  let storedDraft:Record<string,unknown>|null=null,draftPin:string|null=null,storedAnnotation:Record<string,unknown>|null=null;
  let storedReceipt:Record<string,unknown>|null=null;
  const pythonJson=(v:unknown):string=>Array.isArray(v)?"["+v.map(pythonJson).join(", ")+"]":
    v!==null&&typeof v==="object"?"{"+Object.keys(v).sort().map(k=>JSON.stringify(k)+": "+pythonJson((v as Record<string,unknown>)[k])).join(", ")+"}":JSON.stringify(v);
  const state=()=>({package_sha256:pin,draft_sha256:draftPin,draft:storedDraft,annotation:storedAnnotation,
    receipt:storedReceipt,training_authorized:false});
  const queue=()=>{const status=storedReceipt?"reviewed":storedAnnotation?"submission-recovery":storedDraft?"saved-draft":"awaiting-review";
    const reviewed=status==="reviewed"?1:0;
    return {schema:"gobshite.decte-review-queue.v1",regional_lead_is_accent_confirmation:false,
      training_authorized:false,tasks:[{package_sha256:pin,interview:"decten1tlsg01",regional_lead:"north-east",
        speaker_count:1,speaker_band:"one",publisher_flags:[],interval_index:0,proposal_index:0,duration_seconds:5,
        status,draft_sha256:draftPin,review_sha256:storedReceipt?.review_sha256??null,
        coverage_gap:reviewed?0:3,priority_reason:status==="reviewed"?"Already reviewed; source replay on open":
          status==="saved-draft"?"Resume saved draft":status==="submission-recovery"?"Recover interrupted submission":
          "Fill under-reviewed coverage: regional lead north-east, one-speaker intervals, interview decten1tlsg01",priority:1}],
      coverage:{regional_lead:[{key:"north-east",total:1,reviewed,fraction:reviewed}],
        speaker_band:[{key:"one",total:1,reviewed,fraction:reviewed}],
        interview:[{key:"decten1tlsg01",total:1,reviewed,fraction:reviewed}]}};
  };
  await page.route("**/api/review",async route=>{
    expect(route.request().headers().authorization).toBe("Bearer "+"t".repeat(32));
    const r=route.request().postDataJSON();
    if(r.operation==="decte-queue")return route.fulfill({json:queue()});
    if(r.operation==="decte-task"){expect(r.package_sha256).toBe(pin);return route.fulfill({json:task});}
    expect(r.package_sha256).toBe(pin);
    if(r.operation==="decte-detail")return route.fulfill({json:{...task,waveform}});
    if(r.operation==="decte-audio")return route.fulfill({body:wav,contentType:"audio/wav"});
    if(r.operation==="decte-draft-load")return route.fulfill({json:state()});
    if(r.operation==="decte-draft-save"){
      expect(r.expected_sha256).toBe(draftPin);
      storedDraft=r.draft;draftPin=createHash("sha256").update(pythonJson(r.draft)+"\n").digest("hex");
      if(r.draft.pending)storedAnnotation={schema:"gobshite.decte-independent-review.v1",package_sha256:pin,
        listening_evidence_sha256:r.draft.evidence,independent_of_asr:true,decision:r.draft.decision,
        words:r.draft.words.map((w:{text:string;start:string;end:string})=>({text:w.text,start:Number(w.start),end:Number(w.end)}))};
      return route.fulfill({json:state()});
    }
    expect(r.operation).toBe("decte-submit");submissions.push(r);
    expect(r.annotation).toEqual(storedAnnotation);
    if(submissions.length===1)return route.fulfill({status:503,json:{error:"Simulated lost response"}});
    storedReceipt={package_sha256:pin,annotation_sha256:createHash("sha256").update(pythonJson(r.annotation)+"\n").digest("hex"),
      review_sha256:"b".repeat(64),decision:r.annotation.decision,reference_words:r.annotation.words.length,training_authorized:false};
    return route.fulfill({json:storedReceipt});
  });
  await page.goto("/decte");
  await page.locator("#decte-token").fill("t".repeat(32));
  await page.getByRole("button",{name:"Load listening task"}).click();
  await expect(page.getByRole("heading",{name:"Review queue",exact:true})).toBeVisible();
  await expect(page.getByText("decten1tlsg01",{exact:true}).first()).toBeVisible();
  await expect(page.getByRole("heading",{name:"Native audio",exact:true})).toBeVisible();
  await expect(page.locator("audio")).toHaveAttribute("src",/^blob:/);
  const waveformControl=page.getByRole("img",{name:"Recording waveform; click to seek"});
  const bounds=await waveformControl.boundingBox();if(!bounds)throw Error("Missing waveform");
  await waveformControl.click({position:{x:bounds.width*.2,y:40}});
  await page.getByRole("button",{name:"Add word at playhead"}).click();
  await page.getByRole("textbox",{name:"Word 1",exact:true}).fill("two words");
  await page.getByRole("textbox",{name:"Word 1 start"}).fill("336000");
  await page.getByRole("textbox",{name:"Word 1 end"}).fill("344000");
  await page.locator("select").selectOption("usable-for-further-review");
  await page.getByLabel("Private listening evidence SHA-256").fill("c".repeat(64));
  await expect(page.getByRole("checkbox")).toBeDisabled();
  await page.getByRole("textbox",{name:"Word 1",exact:true}).fill("Hello");
  await expect(page.getByRole("checkbox")).toBeEnabled();
  await page.getByRole("button",{name:"Add word at playhead"}).click();
  await page.getByRole("textbox",{name:"Word 2",exact:true}).fill("there");
  await page.getByRole("textbox",{name:"Word 2 start"}).fill("352000");
  await page.getByRole("textbox",{name:"Word 2 end"}).fill("364000");
  await page.getByRole("button",{name:"Save private draft"}).click();
  await expect(page.getByText("Saved local draft",{exact:true})).toBeVisible();
  await page.reload();
  await page.locator("#decte-token").fill("t".repeat(32));
  await page.getByRole("button",{name:"Load listening task"}).click();
  await expect(page.getByRole("textbox",{name:"Word 2",exact:true})).toHaveValue("there");
  await expect(page.getByRole("checkbox")).not.toBeChecked();
  await page.getByRole("checkbox").check();
  await mkdir(info.outputDir,{recursive:true});
  await page.screenshot({path:info.outputPath("decte-independent-listening.png"),fullPage:true});
  await page.getByRole("button",{name:"Submit independent review"}).click();
  await expect(page.locator(".notice")).toContainText("exact annotation is locked");
  await expect(page.getByRole("textbox",{name:"Word 1",exact:true})).toBeDisabled();
  await page.reload();
  await page.locator("#decte-token").fill("t".repeat(32));
  await page.getByRole("button",{name:"Load listening task"}).click();
  await expect(page.getByRole("textbox",{name:"Word 1",exact:true})).toBeDisabled();
  await page.getByRole("button",{name:"Retry exact submission"}).click();
  await expect(page.locator(".success")).toContainText("Review recorded.");
  expect(submissions).toHaveLength(2);expect(submissions[0]).toEqual(submissions[1]);
  await page.reload();
  await page.locator("#decte-token").fill("t".repeat(32));
  await page.getByRole("button",{name:"Load listening task"}).click();
  await expect(page.locator(".success")).toContainText("Review recorded.");
  await expect(page.getByRole("textbox",{name:"Word 1",exact:true})).toBeDisabled();
  expect(submissions[0]).toMatchObject({annotation:{words:[{text:"Hello",start:336000,end:344000},{text:"there",start:352000,end:364000}]}});
});
