"""Frozen WavLM regional acoustic classification, not speaker recognition.

The training manifest must contain explicitly reviewed labels and permission.
No transcript, station, location, speaker identity or group ID enters the model.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

from .dataset import write_jsonl
from .geezer_media import file_hash
from .radio_acoustic import RATE, REVISION, model_receipt, read_json, read_pcm
from .style import DIALECTS

SCHEMA='gobshite.accent-training.v1'
OTHER='other-accent'
SPLITS=('train','dev')
MAX_CASES=3000
MIN_COVERAGE={'train':(20,5),'dev':(10,3)}
GROUP=re.compile(r'[a-zA-Z0-9_.-]{1,100}')
HEX=re.compile(r'[0-9a-f]{64}')


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def manifest_rows(path):
    path=Path(path).resolve(strict=True)
    obj=read_json(path,limit=16*1024*1024)
    if (set(obj)!={'schema','labels','independence_evidence','cases'} or obj['schema']!=SCHEMA
            or not isinstance(obj['labels'],list) or not 2<=len(obj['labels'])<=len(DIALECTS)+1
            or any(not isinstance(v,str) or v not in (*DIALECTS,OTHER) for v in obj['labels'])
            or len(set(obj['labels']))!=len(obj['labels']) or OTHER not in obj['labels']
            or not isinstance(obj['independence_evidence'],str)
            or not 20<=len(obj['independence_evidence'].strip())<=2000
            or not isinstance(obj['cases'],list) or not 1<=len(obj['cases'])<=MAX_CASES):
        raise ValueError('Require reviewed regional labels, other-accent negatives and independent train/dev groups')
    labels=sorted(obj['labels'])
    speakers, sources, hashes={}, {}, set()
    rows=[]
    counts=Counter()
    groups=defaultdict(set)
    for r in obj['cases']:
        if (not isinstance(r,dict) or set(r)!={'audio','sha256','label','split','speaker_group','source_group',
                    'reviewer','attribution_evidence','rights_evidence','allow_training'}):
            raise ValueError('Invalid acoustic training case')
        if (r['label'] not in labels or r['split'] not in SPLITS or r['allow_training'] is not True
                or any(not isinstance(r[k],str) or not GROUP.fullmatch(r[k]) for k in ('speaker_group','source_group'))
                or any(not isinstance(r[k],str) or not 10<=len(r[k].strip())<=2000 for k in ('attribution_evidence','rights_evidence'))
                or not isinstance(r['reviewer'],str) or not 1<=len(r['reviewer'].strip())<=100
                or not isinstance(r['sha256'],str) or not HEX.fullmatch(r['sha256'])
                or not isinstance(r['audio'],str)):
            raise PermissionError('Require exact reviewed accent, source/speaker groups and explicit training permission')
        audio=(path.parent/r['audio']).resolve(strict=True)
        if Path(r['audio']).is_absolute() or not audio.is_relative_to(path.parent) or not audio.is_file():
            raise ValueError('Audio must be inside the manifest directory')
        if r['sha256'] in hashes or file_hash(audio)!=r['sha256']:
            raise ValueError('Duplicate or changed acoustic training sample')
        hashes.add(r['sha256'])
        if speakers.setdefault(r['speaker_group'],(r['split'],r['label']))!=(r['split'],r['label']):
            raise ValueError('Speaker group crosses splits or labels')
        if sources.setdefault(r['source_group'],r['split'])!=r['split']:
            raise ValueError('Source group crosses splits')
        pcm=read_pcm(audio)
        if len(pcm)>RATE*10*2:
            raise ValueError('Provide reviewed clean speech windows of 3–10 seconds')
        count_key=(r['split'],r['label'])
        counts[count_key]+=1
        groups[count_key].add(r['speaker_group'])
        rows.append((audio,r))
    coverage={}
    for split,(min_clips,min_groups) in MIN_COVERAGE.items():
        coverage[split]={}
        for label in labels:
            k=(split,label)
            if counts[k]<min_clips or len(groups[k])<min_groups:
                raise ValueError(f'Insufficient {split} coverage for {label}: need {min_clips} clips and {min_groups} speaker groups')
            coverage[split][label]={'clips':counts[k],'speaker_groups':len(groups[k])}
    return sorted(rows,key=lambda x:(x[1]['split'],x[1]['sha256'])),labels,coverage,file_hash(path)


def weights(records):
    """Equal total weight per class, then per reviewed speaker within class."""
    counts=Counter((r['label'],r['speaker_group']) for r in records)
    groups=defaultdict(set)
    for r in records:
        groups[r['label']].add(r['speaker_group'])
    return [1/(len(groups[r['label']])*counts[(r['label'],r['speaker_group'])]) for r in records]


def metrics(records,predictions,labels):
    if len(records)!=len(predictions) or not records:
        raise ValueError('Incomplete evaluation predictions')
    conf={label:{p:0 for p in labels} for label in labels}
    groups=defaultdict(Counter)
    for row,p in zip(records,predictions):
        actual=row['label']
        conf[actual][p]+=1
        g=groups[(actual,row['speaker_group'])]
        g['n']+=1
        g['correct']+=int(actual==p)
    by_label={}
    for label in labels:
        n=sum(conf[label].values())
        group_rates=[v['correct']/v['n'] for (l,_),v in groups.items() if l==label]
        by_label[label]={'recall':conf[label][label]/n if n else 0.,
                         'speaker_balanced_recall':sum(group_rates)/len(group_rates) if group_rates else 0.}
    return {'accuracy':sum(conf[l][l] for l in labels)/len(records),
            'macro_recall':sum(x['recall'] for x in by_label.values())/len(labels),
            'speaker_balanced_macro_recall':sum(x['speaker_balanced_recall'] for x in by_label.values())/len(labels),
            'classes':by_label,'confusion':conf}


def plan(manifest):
    rows,labels,coverage,sha=manifest_rows(manifest)
    return {'schema':SCHEMA,'manifest_sha256':sha,'labels':labels,'coverage':coverage,
            'cases':len(rows),'training_started':False,
            'limitations':'Reviewed operator labels and group separation; not independent verification of origin or training rights.'}


def train(manifest,base,output,*,base_id,revision,device='cpu',epochs=10,learning_rate=.001,seed=42):
    if (not isinstance(base_id,str) or not 1<=len(base_id)<=160
            or not isinstance(revision,str) or not REVISION.fullmatch(revision)
            or device not in ('cpu','cuda') or type(epochs) is not int or not 1<=epochs<=100
            or type(learning_rate) not in (int,float) or not math.isfinite(learning_rate) or not 0<learning_rate<=.1
            or type(seed) is not int or not 0<=seed<2**32):
        raise ValueError('Invalid pinned base or training settings')
    base=Path(base).resolve(strict=True)
    output=Path(output).resolve()
    manifest=Path(manifest).resolve(strict=True)
    if output.exists() or base.is_relative_to(output) or output.is_relative_to(base):
        raise FileExistsError('Choose a fresh output directory separate from base')
    rows,labels,coverage,manifest_hash=manifest_rows(manifest)
    before=model_receipt(base)
    import numpy as np
    import torch
    from transformers import AutoFeatureExtractor, WavLMConfig, WavLMForSequenceClassification
    if device=='cuda' and not torch.cuda.is_available():
        raise RuntimeError('CUDA requested but unavailable')
    torch.manual_seed(seed)
    if read_json(base/'config.json').get('model_type')!='wavlm':
        raise ValueError('Expected a WavLM checkpoint')
    cfg=WavLMConfig.from_pretrained(str(base),local_files_only=True)
    if cfg.model_type!='wavlm' or cfg.use_weighted_layer_sum:
        raise ValueError('Require a WavLM base with standard last-layer pooling')
    cfg.num_labels=len(labels)
    cfg.id2label=dict(enumerate(labels))
    cfg.label2id={l:i for i,l in enumerate(labels)}
    cfg.problem_type='single_label_classification'
    model,load_info=WavLMForSequenceClassification.from_pretrained(
        str(base),config=cfg,local_files_only=True,trust_remote_code=False,use_safetensors=True,
        ignore_mismatched_sizes=True,output_loading_info=True)
    # Missing/replaced head weights are expected; a randomly initialized
    # speech backbone would invalidate the claimed transfer-learning run.
    for k in load_info.get('missing_keys',[]):
        if k.startswith('wavlm.') and k!='wavlm.masked_spec_embed':
            raise ValueError('Incomplete pretrained WavLM backbone')
    for item in load_info.get('mismatched_keys',[]):
        name=item[0] if isinstance(item,(tuple,list)) else item
        if name.startswith('wavlm.'):
            raise ValueError('Incompatible pretrained WavLM backbone')
    if load_info.get('error_msgs'):
        raise RuntimeError('WavLM weight loading reported errors')
    extractor=AutoFeatureExtractor.from_pretrained(str(base),local_files_only=True,trust_remote_code=False)
    if getattr(extractor,'sampling_rate',None)!=RATE:
        raise ValueError('Expected 16 kHz WavLM feature extractor')
    model.to(device).eval()
    model.wavlm.requires_grad_(False)
    # Train fresh head even if the local base already includes a task head.
    model.projector.reset_parameters()
    model.classifier.reset_parameters()
    records={s:[] for s in SPLITS}
    features={s:[] for s in SPLITS}
    # Extract frozen, mean-pooled speech features once. They stay in RAM,
    # are never returned or persisted as speaker embeddings.
    for index,(path,r) in enumerate(rows):
        if file_hash(path)!=r['sha256']:
            raise ValueError('Acoustic sample changed before feature extraction')
        pcm=read_pcm(path)
        if len(pcm)>RATE*10*2:
            raise ValueError('Training window too long')
        signal=np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768
        inputs=extractor(signal,sampling_rate=RATE,return_tensors='pt')
        args={k:v.to(device) for k,v in inputs.items()}
        with torch.no_grad():
            hidden=model.wavlm(**args).last_hidden_state
            # Single unpadded waveform. Projection is linear, so pooled
            # hidden then projected equals the standard classification head.
            feature=hidden.mean(dim=1).squeeze(0).float().cpu()
        if not torch.isfinite(feature).all() or file_hash(path)!=r['sha256']:
            raise ValueError('Invalid features or changed audio')
        records[r['split']].append(r)
        features[r['split']].append(feature)
        if (index+1)%25==0 or index+1==len(rows):
            print(json.dumps({'stage':'extract','completed':index+1,'total':len(rows)}),flush=True)
    x={s:torch.stack(features[s]).to(device) for s in SPLITS}
    y={s:torch.tensor([cfg.label2id[r['label']] for r in records[s]],device=device) for s in SPLITS}
    w=torch.tensor(weights(records['train']),dtype=torch.float32,device=device)
    w=w/w.mean()
    optimizer=torch.optim.AdamW([*model.projector.parameters(),*model.classifier.parameters()],lr=learning_rate)
    generator=torch.Generator().manual_seed(seed)
    history=[]
    def logits(feats):
        return model.classifier(model.projector(feats))
    for epoch in range(epochs):
        total=0.
        for idx in torch.randperm(len(records['train']),generator=generator).split(32):
            idx=idx.to(device)
            optimizer.zero_grad(set_to_none=True)
            losses=torch.nn.functional.cross_entropy(logits(x['train'][idx]),y['train'][idx],reduction='none')
            loss=(losses*w[idx]).mean()
            if not torch.isfinite(loss):
                raise RuntimeError('Non-finite accent training loss')
            loss.backward()
            optimizer.step()
            total+=float(loss.detach())*len(idx)
        with torch.no_grad():
            dev=logits(x['dev'])
            pred=[labels[i] for i in dev.argmax(dim=-1).cpu().tolist()]
            m=metrics(records['dev'],pred,labels)
            report={'epoch':epoch+1,'train_weighted_loss':total/len(records['train']),
                    'dev_macro_recall':m['macro_recall'],'dev_speaker_balanced_macro_recall':m['speaker_balanced_macro_recall']}
        history.append(report)
        print(json.dumps({'stage':'fit',**report}),flush=True)
    if file_hash(manifest)!=manifest_hash or model_receipt(base)!=before:
        raise ValueError('Training manifest or base checkpoint changed')
    if any(file_hash(p)!=r['sha256'] for p,r in rows):
        raise ValueError('Training audio changed')
    output.mkdir(parents=True,exist_ok=False,mode=0o700)
    checkpoint=output/'model'
    model.save_pretrained(checkpoint,safe_serialization=True)
    extractor.save_pretrained(checkpoint)
    saved=model_receipt(checkpoint.resolve())
    # Verify the actual standard inference path on every dev sample after
    # reload, rather than promoting from cached-feature logits alone.
    del x,features,optimizer,model
    reloaded=WavLMForSequenceClassification.from_pretrained(str(checkpoint),
               local_files_only=True,use_safetensors=True,trust_remote_code=False).to(device).eval()
    actual=[]
    with torch.no_grad():
        for path,r in rows:
            if r['split']!='dev':
                continue
            if file_hash(path)!=r['sha256']:
                raise ValueError('Development audio changed before reload evaluation')
            signal=np.frombuffer(read_pcm(path),dtype='<i2').astype(np.float32)/32768
            args=extractor(signal,sampling_rate=RATE,return_tensors='pt')
            p=reloaded(**{k:v.to(device) for k,v in args.items()}).logits[0]
            if not torch.isfinite(p).all():
                raise RuntimeError('Non-finite reloaded classifier output')
            actual.append(labels[int(p.argmax().cpu())])
    if actual!=pred:
        raise RuntimeError('Reloaded inference disagrees with frozen-feature evaluation')
    if file_hash(manifest)!=manifest_hash or any(file_hash(p)!=r['sha256'] for p,r in rows):
        raise ValueError('Training inputs changed during reload evaluation')
    if model_receipt(checkpoint.resolve())!=saved:
        raise ValueError('Saved model changed')
    revision_out=digest(saved)
    result={'schema':'gobshite.accent-training-result.v1','manifest_sha256':manifest_hash,
            'base_id':base_id,'base_revision':revision,'base_files':before,'labels':labels,'coverage':coverage,
            'settings':{'epochs':epochs,'learning_rate':learning_rate,'seed':seed,'device':device,
                        'backbone_frozen':True,'class_and_speaker_balancing':True},
            'history':history,'dev':metrics(records['dev'],actual,labels),
            'model':{'path':str(checkpoint.resolve()),'model_id':'gobshite-local/wavlm-regional',
                     'revision':revision_out},'model_files':saved,'reload_verified':True,
            'input_audio_hashes':sorted(r['sha256'] for _,r in rows),
            'input_group_hashes':sorted({hashlib.sha256(r[k].encode()).hexdigest()
                                         for _,r in rows for k in ('speaker_group','source_group')}),
            'radio_qualified':False,'training_authorized_by_report':False,
            'next_action':'qualify on independent radio target, other-accent and non-speech windows'}
    write_jsonl(output/'training-result.jsonl',[result])
    return result
