import json
from pathlib import Path
from types import SimpleNamespace
from importlib.resources import files

import pytest

from gobshite import benchmark, dpo, review
from gobshite.cli import main
from gobshite.dataset import prepare, read_jsonl, source_id, write_jsonl
from gobshite.export import export_adapter
from gobshite.models import MODELS, encode_seq2seq, model_policy, render_encoder_prompt
from gobshite.prompt import messages
from gobshite.style import DIALECTS, ERAS, Style


class TinyTokenizer:
    def __call__(self, text=None, *, text_target=None, truncation=False, add_special_tokens=True):
        assert not truncation
        ids = [ord(c) % 17 + 2 for c in (text if text is not None else text_target)] + [1]
        return {'input_ids': ids, 'attention_mask': [1] * len(ids)}


def test_seq2seq_separate_inputs_and_targets():
    tok = TinyTokenizer()
    row = {'prompt': [{'role':'system','content':'Rewrite'},{'role':'user','content':'Input'}], 'completion':[{'role':'assistant','content':'Output'}]}
    encoded = encode_seq2seq(tok, row, 100)
    assert encoded['input_ids'] == tok(render_encoder_prompt(row['prompt']))['input_ids']
    assert encoded['labels'] == tok(text_target='Output')['input_ids']
    assert len(encoded['input_ids']) != len(encoded['labels'])
    with pytest.raises(ValueError, match='no silent truncation'):
        encode_seq2seq(tok, row, 4)
    with pytest.raises(ValueError, match='unquantized'):
        model_policy('google/flan-t5-base', True)
    with pytest.raises(ValueError, match='multimodal'):
        model_policy('Qwen/Qwen3.5-2B', False)


def test_logprob_masks_and_dpo_objective():
    torch = pytest.importorskip('torch')
    logits = torch.tensor([[[1., 2., 3.], [3., 1., 2.], [2., 3., 1.], [1., 2., 3.]]], requires_grad=True)
    labels = torch.tensor([[-100, -100, 2, 1]])
    got = dpo.completion_logprob(logits, labels, seq2seq=False)
    expected = torch.log_softmax(logits, dim=-1)[0, 1, 2] + torch.log_softmax(logits, dim=-1)[0, 2, 1]
    assert torch.allclose(got[0], expected)
    got.backward()
    assert torch.all(logits.grad[0, 0] == 0) and torch.all(logits.grad[0, 3] == 0)
    seq = dpo.completion_logprob(logits.detach(), labels, seq2seq=True)
    assert torch.allclose(seq[0], torch.log_softmax(logits.detach(), dim=-1)[0, 2, 2] + torch.log_softmax(logits.detach(), dim=-1)[0, 3, 1])
    a, b = torch.tensor([-3.]), torch.tensor([-4.])
    base, margin = dpo.dpo_loss(a, b, a, b, .1)
    assert base.item() == pytest.approx(.69314718) and margin.item() == 0
    better, _ = dpo.dpo_loss(a+1, b, a, b, .1)
    worse, _ = dpo.dpo_loss(a-1, b, a, b, .1)
    assert better < base < worse


@pytest.mark.parametrize('kind', ['causal', 'seq2seq'])
def test_real_cpu_dpo_optimizer(kind):
    torch = pytest.importorskip('torch')
    torch.manual_seed(42)
    class Toy(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.logit = torch.nn.Parameter(torch.zeros(3))
        def prepare_decoder_input_ids_from_labels(self, labels):
            return torch.cat((torch.zeros_like(labels[:, :1]), labels[:, :-1]), dim=1)
        def forward(self, input_ids, attention_mask, use_cache, decoder_input_ids=None):
            tokens = input_ids if decoder_input_ids is None else decoder_input_ids
            return SimpleNamespace(logits=self.logit.expand(tokens.shape[0], tokens.shape[1], -1))
    def enc(token):
        if kind == 'causal':
            return {'input_ids':[0, token], 'attention_mask':[1,1], 'labels':[-100,token]}
        return {'input_ids':[0,0], 'attention_mask':[1,1], 'labels':[token]}
    model = Toy()
    pair = (enc(1), enc(2))
    refs = dpo.reference_scores(model, [pair], kind=kind, device='cpu')
    assert refs[0][0] == pytest.approx(refs[0][1])
    result = dpo.train_policy(model, [pair]*3, [pair], kind=kind, device='cpu', beta=1., learning_rate=.1, epochs=3, gradient_accumulation=2, seed=42, max_steps=4)
    assert result['global_step'] == 4 and result['eval_preference_accuracy'] == 1
    assert result['eval_loss'] < .6932 and result['eval_mean_reward_margin'] > 0
    assert model.logit[1] > model.logit[2]


def make_review_export(root):
    journal = root/'review.sqlite'
    review.init(journal)
    rows=[]
    for source, good, bad, dialect in [('The drill is broken.','The drill has packed in.','The drill is fine.','brighton-town-boy'), ('The door is locked.','The door is bloody locked.','The door is open.','east-end-cockney')]:
        for output in (good, bad):
            rows.append({'source': source, 'source_id': source_id(source), 'output':output,'style':{'dialect':dialect},'review':'pending','provenance':{'origin':'original test','rights':'original'}})
    review.import_rows(journal, rows)
    for item in review.entries(journal):
        rejected = item['original']['output'] in ('The drill is fine.', 'The door is open.')
        review.decide(journal,item['id'],status='rejected' if rejected else 'approved',reviewer='reviewer',rights='original',rights_note='Original test',checks=review.CHECKS if not rejected else (),reasons=('fidelity',) if rejected else (),expected_revision=item['decision_id'])
    items = review.entries(journal)
    for group in {x['group_id'] for x in items}:
        a = next(x for x in items if x['group_id']==group and x['status']=='approved')
        b = next(x for x in items if x['group_id']==group and x['status']=='rejected')
        review.prefer(journal,a['id'],b['id'],reviewer='reviewer',reason='Fidelity',chosen_revision=a['decision_id'],rejected_revision=b['decision_id'])
    out=root/'export'
    review.export(journal,out)
    return out


def test_dpo_review_gate_and_hash(owned_tmp):
    export = make_review_export(owned_tmp)
    manifest, train, evaluation = dpo.load_review_export(export)
    assert manifest['version'] == 2 and len(train) == len(evaluation) == 1
    assert train[0]['source_id'] != evaluation[0]['source_id']
    path = export/'dpo-train.jsonl'
    train[0]['review']='pending'
    write_jsonl(path,train,overwrite=True)
    with pytest.raises(ValueError,match='hash'):
        dpo.load_review_export(export)
    # Even if a hash is refreshed, pending preferences are not eligible.
    manifest['sha256']['dpo-train']=dpo.sha256(path)
    write_jsonl(export/'manifest.jsonl',[manifest],overwrite=True)
    with pytest.raises(ValueError,match='reviewed preference'):
        dpo.load_review_export(export)


def test_dpo_sft_split_mismatch_rejected_before_runtime(owned_tmp):
    export = make_review_export(owned_tmp)
    sft=owned_tmp/'sft';sft.mkdir()
    (sft/'run.json').write_text(json.dumps({'stage':'sft','global_step':1,'train_sha256':'different'}))
    with pytest.raises(ValueError,match='same joint'):
        dpo.train_dpo(export,sft,owned_tmp/'out')
    assert not (owned_tmp/'out').exists()


def test_benchmark_coverage_disjoint_and_comparison(owned_tmp):
    rows=benchmark.cases()
    assert len(rows)==2*len(DIALECTS)+len(ERAS)+3==180
    assert {r['style']['dialect'] for r in rows}==set(DIALECTS)
    seed=files('gobshite.data').joinpath('seed.jsonl').read_text(encoding='utf-8')
    train, evaluation=prepare([json.loads(line) for line in seed.splitlines()])
    write_jsonl(owned_tmp/'train.jsonl',train);write_jsonl(owned_tmp/'eval.jsonl',evaluation)
    benchmark.check_disjoint(rows,owned_tmp)
    overlap={'source_id':rows[0]['source_id'],'prompt':messages(rows[0]['source'],Style.from_dict(rows[0]['style'])),'completion':[{'role':'assistant','content':'Test'}]}
    write_jsonl(owned_tmp/'train.jsonl',[overlap],overwrite=True)
    with pytest.raises(ValueError,match='overlaps'):
        benchmark.check_disjoint(rows,owned_tmp)
    class Fake:
        def generate(self,prompt): return json.loads(prompt[1]['content'])['source']
    report=benchmark.evaluate(rows[:2],Fake())
    assert report['completed']==report['structural_passes']==2 and report['changed_passes']==0
    report.update(fixture_sha256='abc',generation_settings={'seed':42}, model='fake-a')
    a,b=owned_tmp/'a.json',owned_tmp/'b.json'
    a.write_text(json.dumps(report));b.write_text(json.dumps({**report,'model':'fake-b'}))
    compared=benchmark.compare([a,b])
    assert compared['blinded_cases'][0]['source']==rows[0]['source']
    assert len(compared['blinded_cases'][0]['alternatives'])==2
    b.write_text(json.dumps({**report,'fixture_sha256':'different'}))
    with pytest.raises(ValueError,match='identical fixture'):
        benchmark.compare([a,b])


def test_adapter_export_is_pinned_and_hash_checked(owned_tmp):
    run=owned_tmp/'run';adapter=run/'adapter';adapter.mkdir(parents=True)
    model='Qwen/test';revision='a'*40
    (adapter/'adapter_config.json').write_text(json.dumps({'peft_type':'LORA','base_model_name_or_path':model}))
    # Fixture bytes only: verifies packaging, not model loading.
    (adapter/'adapter_model.safetensors').write_bytes(b'test fixture')
    (adapter/'tokenizer.json').write_text('{}')
    (adapter/'private.log').write_text('not for export')
    (run/'run.json').write_text(json.dumps({'model':model,'resolved_revision':revision,'global_step':1,'adapter_sha256':dpo.fingerprint_adapter(adapter)}))
    out=owned_tmp/'portable';manifest=export_adapter(run,out)
    assert manifest['base_revision']==revision and not (out/'private.log').exists()
    assert json.loads((out/'adapter_config.json').read_text())['revision']==revision
    assert manifest['files_sha256']['adapter_model.safetensors']==dpo.sha256(out/'adapter_model.safetensors')
    (adapter/'adapter_model.safetensors').write_bytes(b'changed')
    with pytest.raises(ValueError,match='changed'):
        export_adapter(run,owned_tmp/'bad')


def test_m4_cli_offline(owned_tmp,capsys):
    assert main(['models'])==0
    assert len(json.loads(capsys.readouterr().out))==len(MODELS)
    path=owned_tmp/'fixture.jsonl'
    assert main(['benchmark-plan',str(path),'--dialect','brighton-town-boy','--dialect','east-end-cockney'])==0
    rows=read_jsonl(path)
    assert len(rows)==6 and all(r['provenance']['rights']=='evaluation-only' for r in rows)


@pytest.mark.parametrize('kind', ['causal', 'seq2seq'])
def test_tiny_transformers_peft_dpo_and_merge(kind, owned_tmp):
    """No pretrained weights/tokenizer downloaded; exercise actual architecture APIs."""
    torch=pytest.importorskip('torch')
    pytest.importorskip('transformers')
    pytest.importorskip('peft')
    from transformers import GPT2Config, GPT2LMHeadModel, T5Config, T5ForConditionalGeneration
    from peft import LoraConfig, get_peft_model
    torch.manual_seed(123)
    threads=torch.get_num_threads();torch.set_num_threads(1)
    try:
        if kind=='causal':
            base=GPT2LMHeadModel(GPT2Config(vocab_size=16,n_positions=16,n_embd=16,n_layer=1,n_head=2,
                                           resid_pdrop=0.,embd_pdrop=0.,attn_pdrop=0.,pad_token_id=0,bos_token_id=1,eos_token_id=2))
            a={'input_ids':[1,3,4,2],'attention_mask':[1]*4,'labels':[-100,-100,4,2]}
            b={'input_ids':[1,3,5,2],'attention_mask':[1]*4,'labels':[-100,-100,5,2]}
        else:
            base=T5ForConditionalGeneration(T5Config(vocab_size=16,d_model=16,d_ff=32,num_layers=1,num_decoder_layers=1,
                                                     num_heads=2,d_kv=8,decoder_start_token_id=0,pad_token_id=0,eos_token_id=1,dropout_rate=0.))
            a={'input_ids':[2,3,1],'attention_mask':[1]*3,'labels':[4,1]}
            b={'input_ids':[2,3,1],'attention_mask':[1]*3,'labels':[5,1]}
        policy=get_peft_model(base,LoraConfig(r=2,lora_alpha=4,target_modules='all-linear',lora_dropout=0.,task_type='CAUSAL_LM' if kind=='causal' else 'SEQ_2_SEQ_LM'))
        frozen={n:p.detach().clone() for n,p in policy.named_parameters() if not p.requires_grad}
        initial=dpo.reference_scores(policy,[(a,b)],kind=kind,device='cpu')[0]
        result=dpo.train_policy(policy,[(a,b)],[(a,b)],kind=kind,device='cpu',beta=1.,learning_rate=.01,epochs=2,gradient_accumulation=1,seed=42)
        assert result['global_step']==2 and result['eval_loss']<.6932
        assert all(torch.equal(p,frozen[n]) for n,p in policy.named_parameters() if n in frozen)
        final=dpo.reference_scores(policy,[(a,b)],kind=kind,device='cpu')[0]
        assert final[0]-final[1]>initial[0]-initial[1]
        policy.save_pretrained(owned_tmp/'adapter',safe_serialization=True)
        assert (owned_tmp/'adapter'/'adapter_model.safetensors').is_file()
        merged=policy.merge_and_unload(safe_merge=True)
        actual=dpo.reference_scores(merged,[(a,b)],kind=kind,device='cpu')[0]
        assert actual==pytest.approx(final,abs=1e-4)
    finally:
        torch.set_num_threads(threads)
