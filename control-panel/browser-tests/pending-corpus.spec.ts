import {test,expect} from "@playwright/test";
import {createHash} from "node:crypto";

test("pending corpus navigation, native playback and failed evidence cleanup",async({page},info)=>{
  const token="fixture".repeat(7),schema="gobshite.panel-pending-corpus.v1";
  const id="a".repeat(64),other="b".repeat(64);
  const pcm=Buffer.alloc(16000),wav=Buffer.alloc(44+pcm.length);
  wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);wav.writeUInt32LE(16,16);
  wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(8000,24);wav.writeUInt32LE(16000,28);
  wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(pcm.length,40);pcm.copy(wav,44);
  const detail={schema,clip_id:id,decision:"pending",training_authorized:false,final_review_required:true,export_authorized:false,
    audio:{sample_rate:8000,channels:1,frames:8000,source_frames:[1000,9000],pcm_sha256:createHash("sha256").update(pcm).digest("hex")},
    transcript:"Hello there",words:[{text:"Hello",start:1000,end:4000,confidence:.99,phones:["h","ə"]},
      {text:"there",start:5000,end:8000,confidence:.98,phones:["ð","ɛː"]}],
    quality_intervals:[{start:900,end:9100,speech_quality:.95,clean_background:.96,overlap:0,music:0,clipped:0,bandwidth_hz:4000,aligned:true}],
    origin:{source_id:"fixture",source_kind:"interview",publisher:"Synthetic source",received_utc:"2026-12-31T00:00:00+00:00",
      capture_receipt_sha256:"c".repeat(64)},
    context_inventory:[{field:"region",status:"human-reviewed",interval:null}],
    qualification_sha256:"d".repeat(64),pipeline_sha256:"e".repeat(64)};
  let audioRequests=0,failAudio=false,failDetail=false;
  await page.route("**/api/review",async route=>{
    expect(route.request().headers().authorization).toBe("Bearer "+token);
    const req=route.request().postDataJSON();
    switch(req.operation){
      case "list":return route.fulfill({json:{rows:[],next_after:null,scanned:0,scan_truncated:false}});
      case "corpus-list":
        expect(req).toEqual({operation:"corpus-list",after:null});
        return route.fulfill({json:{schema,clip_ids:[id,other],next_after:null,training_authorized:false}});
      case "corpus-detail":
        expect([id,other]).toContain(req.clip_id);
        expect(req).toEqual({operation:"corpus-detail",clip_id:req.clip_id});
        return route.fulfill(failDetail?{status:403,json:{error:"unavailable"}}:{json:{...detail,clip_id:req.clip_id}});
      case "corpus-audio":{
        expect(req).toEqual({operation:"corpus-audio",clip_id:req.clip_id});
        audioRequests++;
        const body=Buffer.from(wav);if(failAudio)body[44]=1;
        return route.fulfill({body,contentType:"audio/wav"});
      }
      default:return route.abort();
    }
  });
  await page.goto("/");
  await page.getByLabel("Access token").fill(token);
  await page.getByRole("button",{name:"Unlock review queue"}).click();
  await page.getByRole("button",{name:"Pending corpus",exact:true}).click();
  const inspector=page.getByRole("region",{name:"Pending corpus inspector"});
  await inspector.getByRole("button",{name:"Inspect clip "+id}).click();
  await expect(inspector.getByRole("heading",{name:"Synthetic source"})).toBeVisible();
  const word=inspector.getByRole("button",{name:"there",exact:true});
  await expect(word).toBeDisabled();expect(audioRequests).toBe(0);
  await inspector.getByRole("button",{name:"Load verified clip audio"}).click();
  await expect(inspector.getByLabel("Pending clip audio")).toBeVisible();
  await word.click();
  await expect.poll(()=>inspector.getByLabel("Pending clip audio").evaluate((a:HTMLAudioElement)=>a.currentTime)).toBeCloseTo(.5,2);
  await expect(inspector.getByText("4,000 Hz",{exact:true})).toBeVisible();
  await inspector.screenshot({path:info.outputPath("pending-corpus-inspector.png"),animations:"disabled"});
  await inspector.getByRole("button",{name:"Inspect clip "+other}).click();
  await expect(inspector.getByLabel("Pending clip audio")).toHaveCount(0);
  failAudio=true;
  await inspector.getByRole("button",{name:"Load verified clip audio"}).click();
  await expect(inspector.getByRole("alert")).toContainText("unavailable or has changed");
  await expect(inspector.getByRole("heading",{name:"Synthetic source"})).toHaveCount(0);
  failDetail=true;
  await inspector.getByRole("button",{name:"Inspect clip "+id}).click();
  await expect(inspector.getByRole("alert")).toBeVisible();
  failDetail=false;failAudio=false;
  await inspector.getByRole("button",{name:"Refresh corpus"}).click();
  await expect(inspector.getByRole("alert")).toHaveCount(0);
  await inspector.getByRole("button",{name:"Inspect clip "+id}).click();
  await inspector.getByRole("button",{name:"Load verified clip audio"}).click();
  await expect(inspector.getByLabel("Pending clip audio")).toBeVisible();
  await page.getByRole("button",{name:"Recording review",exact:true}).click();
  await expect(inspector).toHaveCount(0);
  await expect(page.getByRole("heading",{name:"Speech review"})).toBeVisible();
  expect(audioRequests).toBe(3);
});
