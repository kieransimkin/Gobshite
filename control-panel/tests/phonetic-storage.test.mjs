import {test} from "node:test";
import assert from "node:assert/strict";
import {validRows,validSymbol,replaceWord,samePhones,readPhoneticResponse,readHypotheses,readVariants} from "../lib/phonetic-storage.mjs";

const words=[{text:"word",start:"10",end:"100"},{text:"two",start:"120",end:"200"}];
const phone={phone:"ɜː",start:10,end:70}, row={word_index:0,status:"annotated",phones:[phone]};
const uncertain={word_index:1,status:"uncertain",phones:[]};
const binding={item_id:"a".repeat(64),prepared_sha256:"b".repeat(64),observation_sha256:"c".repeat(64),frames:1000,source_start:2000};
const transcript={draft_sha256:"d".repeat(64),record:{revision:1,rows:words,human_confirmation_declared:true}};
const response=(changes={},outer={})=>({draft:{draft_sha256:"e".repeat(64),record:{schema:"gobshite.youtube-phonetic-draft.v1",binding,
  transcript_sha256:transcript.draft_sha256,revision:2,rows:[row,uncertain],human_confirmation_declared:true,training_authorized:false,...changes},...outer}});
const window={word_index:0,start:10,end:100,status:"compared"};
const alternatives={status:"hypotheses",training_authorized:false,word:window,variants:[
  {phones:["ɜː"],status:"compared",intervals:[phone]},
  {phones:["ə"],status:"unsupported",intervals:[]}]};

test("IPA symbols and bounded native phone coordinates",()=>{
  for(const s of ["ɜː","t͡ʃ","ə","ʔ"]) assert.equal(validSymbol(s),true);
  for(const s of ["","two phones","a".repeat(65),"\uD800","\u0085","\n"]) assert.equal(validSymbol(s),false);
  assert.equal(validRows([row],false,words),true);
  for(const p of [{...phone,start:9},{...phone,end:101},{...phone,end:10},{...phone,start:10.5},{...phone,phone:""}])
    assert.equal(validRows([{...row,phones:[p]}],false,words),false);
  assert.equal(validRows([{...row,phones:[phone,{phone:"t",start:69,end:90}]}],false,words),false);
});
test("ordered words, uncertainty and completion",()=>{
  assert.equal(validRows([row,uncertain],true,words),true);
  for(const rows of [[row],[uncertain,row],[row,row],[{...uncertain,phones:[phone]}],[{...row,phones:[]}]])
    assert.equal(validRows(rows,true,words),false);
  assert.equal(validRows([],false,words),true);
});
test("replace annotations without mutating original rows",()=>{
  assert.deepEqual(replaceWord([uncertain],0,[phone]),[row,uncertain]);
  assert.deepEqual(replaceWord([row,uncertain],0,[]),[uncertain]);
  assert.deepEqual(replaceWord([row],0,[],true),[{word_index:0,status:"uncertain",phones:[]}]);
  assert.deepEqual(row.phones,[phone]);
});
test("dirty state includes timing, symbol, uncertainty and confirmation",()=>{
  const saved=response().draft;
  assert.equal(samePhones([row,uncertain],true,saved),true);
  assert.equal(samePhones([row,uncertain],false,saved),false);
  assert.equal(samePhones([{...row,phones:[{...phone,end:71}]},uncertain],true,saved),false);
  assert.equal(samePhones([],false,null),true);
});
test("draft load and receipt require current exact transcript and candidate",()=>{
  assert.equal(readPhoneticResponse({draft:null},binding,transcript),null);
  assert.deepEqual(readPhoneticResponse(response(),binding,transcript),response().draft);
  for(const changes of [{transcript_sha256:"f".repeat(64)},{training_authorized:true},{revision:0},
    {binding:{...binding,frames:999}},{rows:[row]}])
    assert.throws(()=>readPhoneticResponse(response(changes),binding,transcript));
  assert.throws(()=>readPhoneticResponse(response(),binding,{...transcript,record:{...transcript.record,human_confirmation_declared:false}}));
});
test("save receipt requires submitted contents and advancing revision",()=>{
  const submitted={rows:[row,uncertain],confirmed:true,previousRevision:1};
  assert.deepEqual(readPhoneticResponse(response(),binding,transcript,submitted),response().draft);
  for(const changes of [{revision:1},{human_confirmation_declared:false},{rows:[{...row,phones:[{...phone,end:71}]},uncertain]}])
    assert.throws(()=>readPhoneticResponse(response(changes),binding,transcript,submitted));
  assert.throws(()=>readPhoneticResponse({draft:null},binding,transcript,submitted));
});
test("original hypothesis windows remain separate and bounded",()=>{
  const list={status:"hypotheses",training_authorized:false,words:[window]};
  assert.deepEqual(readHypotheses(list,1000),list);
  assert.equal(readHypotheses({status:"unavailable",training_authorized:false,words:[]},1000).status,"unavailable");
  for(const words of [[{...window,word_index:1}],[{...window,end:1001}],[window,{...window,word_index:1,start:90}]])
    assert.throws(()=>readHypotheses({...list,words},1000));
});
test("variants cannot change window identity or exceed native bounds",()=>{
  assert.deepEqual(readVariants(alternatives,window,1000),alternatives);
  assert.throws(()=>readVariants({...alternatives,word:{...window,word_index:1}},window,1000));
  for(const variant of [{...alternatives.variants[0],intervals:[{...phone,end:101}]},
    {...alternatives.variants[0],intervals:[{...phone,phone:"t"}]},
    {...alternatives.variants[1],intervals:[phone]}])
    assert.throws(()=>readVariants({...alternatives,variants:[variant]},window,1000));
});
