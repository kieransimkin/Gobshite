import { test } from 'node:test';
import assert from 'node:assert/strict';
import { textOnly, assessRows, MAX_WORDS } from '../lib/transcript-draft.mjs';
const word=(text,start,end)=>({text,start,end});
const check=rows=>assessRows(rows,48000,6480000);
test('copy ASR text but no times or mutation',()=>{
  const source=[{text:'  hello world  ',start:6480000,end:6481000,confidence:.98},{text:'there'}];
  assert.deepEqual(textOnly(source),['hello','world','there'].map(t=>word(t,'','')));
  assert.equal(source[0].start,6480000);
});
test('reject unbounded token copy',()=>{
  assert.throws(()=>textOnly(Array.from({length:MAX_WORDS+1},()=>({text:'a'}))));
  assert.throws(()=>textOnly([{text:'a'.repeat(121)}]));
});
test('exact native source offsets and touching half-open boundaries',()=>{
  assert.deepEqual(check([word('Hello','0','1000'),word('world','1000','48000')]),{words:[{text:'Hello',start:6480000,end:6481000},{text:'world',start:6481000,end:6528000}],errors:['','']});
});
test('gaps are permitted',()=>assert.ok(check([word('a','5','6'),word('b','7','8')]).words));
test('overlap or reversed ordering rejected',()=>{
  for(const start of ['0','50','99']) assert.equal(check([word('a','0','100'),word('b',start,'200')]).words,null);
});
test('invalid native frame drafts rejected',()=>{
  for(const [a,b] of [['','2'],['-1','2'],['1.1','2'],['1','1'],['0','48001'],['2','1'],[' 1','2'],[1,'2']]) assert.equal(check([word('a',a,b)]).words,null);
});
test('reject empty, multiword and control-containing text',()=>{
  for(const t of ['', ' ', 'two words', 'a\u0000b','x'.repeat(121)]) assert.equal(check([word(t,'0','1')]).words,null);
});
test('Unicode words and punctuation survive',()=>assert.equal(check([word('café!','0','1')]).words[0].text,'café!'));
test('reject invalid candidate clocks and word counts',()=>{
  for(const [f,s] of [[0,0],[1,-1],[1,Number.MAX_SAFE_INTEGER],[1.5,0]]) assert.equal(assessRows([word('a','0','1')],f,s).words,null);
  assert.equal(check([]).words,null);assert.equal(check(Array(MAX_WORDS+1).fill(word('a','0','1'))).words,null);
});
test('invalid later row never returns partial words',()=>assert.equal(check([word('a','0','1'),word('b','','')]).words,null));
