import { test, expect } from "@playwright/test";
import { createHash } from "node:crypto";

test("post-listening workspace compares human and StemLab evidence after review",async({page})=>{
  const pin="a".repeat(64),rate=16000,frames=rate*5,start=336000;
  const wav=Buffer.alloc(44+frames*2);
  wav.write("RIFF");wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);wav.writeUInt32LE(16,16);
  wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(rate,24);wav.writeUInt32LE(rate*2,28);
  wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(frames*2,40);
  for(let i=0;i<frames;i++)wav.writeInt16LE(Math.round(8000*Math.sin(i/rate*2*Math.PI*180)),44+i*2);
  const sha=(v:string|Buffer)=>createHash("sha256").update(v).digest("hex");
  const item={package_sha256:pin,interview:"decten1tlsg01",regional_lead:"north-east",interval_index:0,
    decision:"usable-for-further-review",reference_word_error_rate:1,reference_words:1,hypothesis_words:1,
    quality_status:"estimated",quality_context_count:1,overlap_seconds:.5,clipped_fraction:.01,
    event_attention_seconds:0,asr_flags:[],additional_review:true,priority_score:100,
    priority_reason:"Human-approved for further review, not training; Large human/ASR disagreement (100% WER); Speaker overlap detected in the publisher interval; Clipped native frames observed",
    review_sha256:"b".repeat(64),training_eligible:false,training_authorized:false,priority:1};
  const detail={schema:"gobshite.decte-quality-detail.v1",package_sha256:pin,
    interview:"decten1tlsg01",regional_lead:"north-east",publisher_speaker_count:1,publisher_flags:[],
    source:{rate,channels:1,publisher_start:320000,publisher_end:640000,clip_start:start,
      clip_end:start+frames,clip_frames:frames,pcm_sha256:"c".repeat(64),wav_sha256:sha(wav),
      analysis_sha256:"d".repeat(64),alignment_sha256:"e".repeat(64),observation_sha256:"f".repeat(64)},
    review:{decision:"usable-for-further-review",reference_word_error_rate:1,reference_words:1,
      hypothesis_words:1,annotation_sha256:"1".repeat(64),review_sha256:"b".repeat(64),
      independence_basis:"operator-attested-listening"},
    human_words:[{text:"hello",start,end:start+rate}],
    stemlab_words:[{text:"hullo",start,end:start+rate,confidence:.82,anonymous_cluster:"speaker-0000"}],
    comparison:[{kind:"substitution",human:{text:"hello",start,end:start+rate},
      stemlab:{text:"hullo",start,end:start+rate,confidence:.82,anonymous_cluster:"speaker-0000"}}],
    acoustics:{waveform:[{start,end:start+frames,focus_overlap_frames:frames,clipped_frame_fraction:.01,
      zero_frame_fraction:0,stereo_correlation:null,channels:[{rms_dbfs:-25,peak_dbfs:-2,dc_offset:0,
        spectral_energy_99_hz:7200,energy_fraction_above_8khz:.01}]}],
      events:[{start,end:start+frames,focus_overlap_frames:frames,scores:{Speech:.95,Music:.01,Singing:.01}}],
      diarization:[{start,end:start+frames,focus_overlap_frames:frames,activity:"single-cluster-detected",
        speakers:["speaker-0000"]}],
      quality:{status:"estimated",intervals:[{start,end:start+frames,focus_overlap_frames:frames,
        mos:{SIG:3.2,BAK:3.1,OVRL:3.0}}],provenance:{backend:"test"},calibrated_quality_verified:false},
      asr_flags:[],event_provenance:{backend:"test"},asr_provenance:{backend:"test"},
      diarization_provenance:{backend:"test"},analysis:{rate:16000,frames:80000}},
    proposal:{anonymous_cluster:"speaker-0000",speaker_verified:false,alignment_verified:false},
    training_handoff:{allowed:false,training_eligible:false,training_authorized:false,
      blockers:["No training authorization in the source evidence."]}};
  const calls:string[]=[];
  await page.route("**/api/review",async route=>{
    expect(route.request().headers().authorization).toBe("Bearer "+"t".repeat(32));
    const request=route.request().postDataJSON();calls.push(request.operation);
    if(request.operation==="decte-quality-queue")return route.fulfill({json:{
      schema:"gobshite.decte-quality-queue.v1",items:[item],completed:1,additional_review_required:1,
      training_authorized:false}});
    if(request.operation==="decte-quality-detail"){
      expect(request.package_sha256).toBe(pin);return route.fulfill({json:detail});
    }
    expect(request.operation).toBe("decte-audio");expect(request.package_sha256).toBe(pin);
    return route.fulfill({body:wav,contentType:"audio/wav"});
  });
  await page.goto("/decte/quality");
  await page.locator("#quality-token").fill("t".repeat(32));
  await page.getByRole("button",{name:"Load quality queue"}).click();
  await expect(page.getByRole("heading",{name:"Quality and evidence"})).toBeVisible();
  await expect(page.getByRole("heading",{name:"Human annotation vs StemLab hypothesis"})).toBeVisible();
  await expect(page.getByText("hello",{exact:true})).toBeVisible();
  await expect(page.getByText("hullo",{exact:true})).toBeVisible();
  await expect(page.getByText("substitution",{exact:true})).toBeVisible();
  await expect(page.getByText("3.00",{exact:true})).toBeVisible();
  await expect(page.getByText("Blocked — research evidence only")).toBeVisible();
  await expect(page.locator("audio")).toHaveAttribute("src",/^blob:/);
  expect(calls).toEqual(["decte-quality-queue","decte-quality-detail","decte-audio"]);
});
