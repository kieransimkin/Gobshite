import {test,expect} from "@playwright/test";

test("phonetic annotation remains independent and transcript-revision bound",async ({page},info)=>{
  const token="fixture".repeat(7),frames=48000;
  const position={sample_rate:48000,native_frames:[100000,148000],start_ms_floor:2083,end_ms_ceil:3084,
    approximate_seek_url:"https://youtu.be/abcdefghijk?t=2"};
  const item={id:"a".repeat(64),prepared_sha256:"b".repeat(64),observation_sha256:"c".repeat(64),video_id:"abcdefghijk",source_position:position,priority:[false,0,false,0,0]};
  const binding={item_id:item.id,prepared_sha256:item.prepared_sha256,observation_sha256:"c".repeat(64),frames,source_start:100000};
  const detail={video_title:"Synthetic pronunciation",source_position:position,sample_rate:48000,channels:1,frames,
    waveform:Array.from({length:64},(_,i)=>[-Math.abs(Math.sin(i))*.5,Math.abs(Math.sin(i))*.5]),
    words:[{text:"word",start:100100,end:110000,confidence:.9}],asr_flags:[],origin_claims:[],
    observation_sha256:binding.observation_sha256,quality_status:"estimated",accent_status:"unavailable",accent_hypothesis:null};
  let transcript={draft_sha256:"d".repeat(64),record:{schema:"gobshite.youtube-transcript-draft.v1",binding,revision:1,
    rows:[{text:"word",start:"100",end:"10000"},{text:"two",start:"11000",end:"18000"}],
    human_confirmation_declared:true,training_authorized:false}};
  type Phone={phone:string;start:number;end:number};
  type Row={word_index:number;status:string;phones:Phone[]};
  let saved:null|{draft_sha256:string;record:{schema:string;binding:typeof binding;transcript_sha256:string;revision:number;rows:Row[];human_confirmation_declared:boolean;training_authorized:boolean}}=null;
  let saves=0;
  const window={word_index:0,start:100,end:10000,status:"compared"};
  const wav=Buffer.alloc(44+frames*2);
  wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);wav.writeUInt32LE(16,16);
  wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);wav.writeUInt32LE(48000,24);wav.writeUInt32LE(96000,28);
  wav.writeUInt16LE(2,32);wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(wav.length-44,40);
  await page.route("**/api/review",async route=>{
    expect(route.request().headers().authorization).toBe("Bearer "+token);
    const req=route.request().postDataJSON();
    switch(req.operation){
      case "list":return route.fulfill({json:{rows:[item],next_after:null,scanned:1,scan_truncated:false}});
      case "stage-status":return route.fulfill({json:{state:"not-provisioned",decision_sha256:null,receipt:null,training_authorized:false}});
      case "detail":return route.fulfill({json:detail});
      case "audio":return route.fulfill({body:wav,contentType:"audio/wav"});
      case "draft-load":return route.fulfill({json:{draft:transcript}});
      case "acoustic-load":return route.fulfill({json:{draft:null}});
      case "review-readiness":{
        expect(req).toEqual({operation:"review-readiness",item:item.id,prepared_pin:item.prepared_sha256,observation_pin:binding.observation_sha256});
        const confirmed=transcript.record.human_confirmation_declared;
        const phones=confirmed&&saved?.record.transcript_sha256===transcript.draft_sha256?saved:null;
        const draft_blockers=[...(!confirmed?["transcript-unconfirmed"]:[]),"acoustic-unconfirmed",
          ...(confirmed?["word-span-acoustic-coverage-incomplete"]:[]),...(!phones?["phonetic-unconfirmed"]:["phonetic-uncertainty","phonetic-coverage-gaps"])];
        return route.fulfill({json:{schema:"gobshite.youtube-review-readiness.v1",binding,
          transcript:{sha256:transcript.draft_sha256,revision:transcript.record.revision,confirmed},acoustic:null,
          phonetic:phones?{sha256:phones.draft_sha256,revision:1,confirmed:true}:null,
          word_span:confirmed?[100,18000]:null,word_count:confirmed?2:0,word_span_frames:confirmed?17900:0,
          acoustic_interval_count:0,acoustic_complete_count:0,assessed_word_span_frames:0,clear_word_span_frames:0,
          phonetic_word_count:phones?2:0,uncertain_word_count:phones?1:0,phonetic_gap_frames:phones?9000:0,
          draft_blockers,external_checks_not_performed:["independent-alignment-and-speaker-turns","calibrated-quality-and-bandwidth","detector-coverage-and-vetoes","held-out-pipeline-qualification","source-group-independence","active-corpus-grant-and-consent","host-staging-inputs"],draft_checks_clear:false,submission_authorized:false,training_authorized:false}});
      }
      case "phone-hypotheses":
        return route.fulfill({json:req.word_index===null?{status:"hypotheses",words:[window],training_authorized:false}:
          {status:"hypotheses",word:window,variants:[{phones:["ɜː"],status:"compared",intervals:[{phone:"ɜː",start:100,end:1000}]}],training_authorized:false}});
      case "phonetic-load":
        expect(req.transcript_pin).toBe(transcript.draft_sha256);
        return route.fulfill({json:{draft:saved?.record.transcript_sha256===transcript.draft_sha256?saved:null}});
      case "phonetic-save":
        expect(req.transcript_pin).toBe(transcript.draft_sha256);
        expect(req.expected_sha256).toBe(null);
        expect(req.rows).toEqual([{word_index:0,status:"annotated",phones:[{phone:"ɜː",start:100,end:1000}]},{word_index:1,status:"uncertain",phones:[]}]);
        expect(req.confirmed).toBe(true);
        saved={draft_sha256:"e".repeat(64),record:{schema:"gobshite.youtube-phonetic-draft.v1",binding,transcript_sha256:transcript.draft_sha256,revision:1,rows:req.rows,human_confirmation_declared:true,training_authorized:false}};
        return route.fulfill(++saves===1?{status:503,json:{error:"response lost"}}:{json:{draft:saved}});
      case "draft-save":
        expect(req.expected_sha256).toBe(transcript.draft_sha256);
        transcript={draft_sha256:"f".repeat(64),record:{...transcript.record,revision:2,rows:req.rows,human_confirmation_declared:req.confirmed}};
        return route.fulfill({json:{draft:transcript}});
      default:return route.abort();
    }
  });
  await page.goto("/");
  await page.getByLabel("Access token").fill(token);
  await page.getByRole("button",{name:"Unlock review queue"}).click();
  await page.locator(".candidate").click();
  await page.getByRole("button",{name:"Load private audio"}).click();
  await page.getByRole("button",{name:"Load pronunciation hypotheses"}).click();
  await page.getByLabel("Original hypothesis window",{exact:true}).selectOption("0");
  await page.getByRole("button",{name:"Select hypothesis 1 phone 1"}).click();
  await page.getByRole("button",{name:"Load phonetic draft"}).click();
  const editor=page.getByRole("region",{name:"Phonetic annotation"});
  await expect(editor.getByText("0/2 words accounted for · 0 uncertain")).toBeVisible();
  await editor.getByLabel("Phone symbol",{exact:true}).fill("ɜː");
  await editor.getByRole("button",{name:"Add phone from waveform"}).click();
  await editor.getByLabel("Reviewed word",{exact:true}).selectOption("1");
  await editor.getByRole("button",{name:"Mark word uncertain"}).click();
  await editor.getByRole("checkbox").check();
  const save=editor.getByRole("button",{name:"Save phonetic draft"});
  await save.click();
  await expect(page.locator('[role="alert"].notice')).toContainText("Phonetic save not confirmed");
  await expect(editor.getByText("Unsaved phonetic changes")).toBeVisible();
  await save.click();
  await expect(editor.getByText("Saved phonetic revision 1")).toBeVisible();
  await expect(page.getByRole("region",{name:"Review readiness"}).getByText("Resolve uncertain pronunciations")).toBeVisible();
  await editor.getByRole("button",{name:"Restore latest phonetic draft"}).click();
  await expect(editor.getByLabel("Phone 1",{exact:true})).toHaveValue("ɜː");
  await expect(editor.getByRole("checkbox")).toBeChecked();
  await page.screenshot({path:info.outputPath("phonetic-review.png"),fullPage:true,animations:"disabled"});
  await editor.getByLabel("Phone 1",{exact:true}).fill("ə");
  await expect(editor.getByText("Unsaved phonetic changes")).toBeVisible();
  const transcriptEditor=page.locator(".transcript-draft");
  await transcriptEditor.getByRole("textbox").first().fill("changed");
  page.once("dialog",dialog=>dialog.dismiss());
  await transcriptEditor.getByRole("button",{name:"Save draft",exact:true}).click();
  await expect(editor.getByLabel("Phone 1",{exact:true})).toHaveValue("ə");
  page.once("dialog",dialog=>dialog.accept());
  await transcriptEditor.getByRole("button",{name:"Save draft",exact:true}).click();
  await expect(page.getByRole("button",{name:"Load phonetic draft"})).toBeDisabled();
  await expect(editor.getByLabel("Phone 1",{exact:true})).toHaveCount(0);
  await expect(page.getByRole("region",{name:"Review readiness"}).getByText("Save a confirmed transcript")).toBeVisible();
});
