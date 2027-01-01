import {test,expect} from "@playwright/test";

test("licensed review navigates model history and saves only the bound excerpt",async({page})=>{
  const token="fixture".repeat(7);
  const first="a".repeat(64),second="b".repeat(64),taskId="c".repeat(64),pcm="d".repeat(64);
  const history="e".repeat(64),otherHistory="f".repeat(64);
  let saved=false;
  const task={task_id:taskId,pcm_sha256:pcm,reader_id:"2487",frames:128000,rate:16000};
  const wav=Buffer.alloc(44+128000*2);
  wav.write("RIFF",0);wav.writeUInt32LE(wav.length-8,4);wav.write("WAVEfmt ",8);
  wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(1,22);
  wav.writeUInt32LE(16000,24);wav.writeUInt32LE(32000,28);wav.writeUInt16LE(2,32);
  wav.writeUInt16LE(16,34);wav.write("data",36);wav.writeUInt32LE(wav.length-44,40);
  await page.route("**/api/review",async route=>{
    expect(route.request().headers().authorization).toBe("Bearer "+token);
    const req=route.request().postDataJSON();
    if(req.operation==="licensed-review-catalogue"){
      return route.fulfill({json:{models:[{model_sha256:first,cohorts:33,pages:2,eligible_excerpts:1,unreviewed_excerpts:saved?0:1,unavailable_cohorts:0},{model_sha256:second,cohorts:1,pages:1,eligible_excerpts:0,unreviewed_excerpts:0,unavailable_cohorts:0}],
        default_model:first,training_authorized:false}});
    }
    if(req.operation==="licensed-review-list"){
      expect([first,second]).toContain(req.model_sha256);
      expect([0,1]).toContain(req.page);
      const selected=req.model_sha256===first&&req.page===1;
      return route.fulfill({json:{history_sha256:selected?history:otherHistory,
        tasks:selected?[{...task,decision:saved?"useful":null}]:[],training_authorized:false}});
    }
    const bound={model_sha256:first,page:1,history_sha256:history,task_id:taskId,pcm_sha256:pcm};
    if(req.operation==="licensed-review-audio"){
      expect(req).toEqual({operation:"licensed-review-audio",...bound});
      return route.fulfill({body:wav,contentType:"audio/wav"});
    }
    if(req.operation==="licensed-review-save"){
      expect(req).toEqual({operation:"licensed-review-save",...bound,decision:"useful",confirmed:true});
      saved=true;
      return route.fulfill({json:{task_id:taskId,pcm_sha256:pcm,decision:"useful",training_authorized:false}});
    }
    return route.abort();
  });
  await page.goto("/licensed-review");
  await page.getByLabel("Local access token").fill(token);
  await page.getByRole("button",{name:"Load review queue"}).click();
  await expect(page.getByText("Page 1 of 2",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Next page"}).click();
  await expect(page.getByText("Page 2 of 2",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:/Reader 2487/}).click();
  await expect(page.locator("audio")).toBeVisible();
  await expect(page.getByRole("button",{name:"Useful",exact:true})).toBeDisabled();
  await page.getByLabel("I listened to the excerpt and am making an independent judgment.").check();
  await page.getByRole("button",{name:"Useful",exact:true}).click();
  await expect(page.getByText("Judgment saved for future collection ranking.")).toBeVisible();
  await expect(page.getByText("All excerpts on this page have been reviewed.")).toBeVisible();
  await page.getByLabel("Show unreviewed only").uncheck();
  await expect(page.getByRole("button",{name:/Reader 2487.*useful/})).toBeVisible();
  await page.getByLabel("Acoustic model").selectOption(second);
  await expect(page.getByText("Page 1 of 1",{exact:true})).toBeVisible();
  await expect(page.locator("audio")).toHaveCount(0);
  await page.getByLabel("Acoustic model").selectOption(first);
  await page.getByRole("button",{name:"Next page"}).click();
  await expect(page.getByRole("button",{name:/Reader 2487.*useful/})).toBeVisible();
});
