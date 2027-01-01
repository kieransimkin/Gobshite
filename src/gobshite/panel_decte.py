"""Host-selected DECTE independent listening task, no client filesystem paths."""
import base64
import io
import json
import math
import os
import re
from pathlib import Path
import sys
import wave
from array import array

from . import decte_native_review as review
from . import decte_alignment_import as alignment_import
from . import decte_interval_analysis as interval_analysis
from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from . import synthesis_qualification as q
from .dataset import write_jsonl

SCHEMA='gobshite.decte-panel-task.v1'
QUEUE_SCHEMA='gobshite.decte-panel-queue.v1'
QUEUE_VIEW='gobshite.decte-review-queue.v1'
QUALITY_QUEUE='gobshite.decte-quality-queue.v1'
QUALITY_DETAIL='gobshite.decte-quality-detail.v1'
MAX_QUEUE_TASKS=256
MAX_QUEUE_CONFIG=256*1024
MAX_BODY=256*1024
MAX_WAV=8*1024**2
require=manager.require


def load(config,pin):
    path,cfg=review.pinned(config,pin,65536)
    require(isinstance(cfg,dict) and set(cfg)=={'schema','acknowledge_source_terms','xml',
            'audio','alignment','receipt','package','output_root','alignment_sha256',
            'analysis_sha256','package_sha256'} and cfg['schema']==SCHEMA
            and cfg['acknowledge_source_terms'] is True,'Require an explicitly authorized host task')
    for key in ('xml','audio','alignment','receipt'):
        cfg[key]=manager.canonical(cfg[key])
    for key in ('package','output_root'):
        cfg[key]=manager.canonical(cfg[key],directory=True)
    require(not any(manager.overlap(cfg['output_root'],p) for p in
                    (path,cfg['xml'],cfg['audio'],cfg['alignment'],cfg['receipt'],cfg['package'])),
            'Separate private review writer from inputs')
    for key in ('alignment_sha256','analysis_sha256','package_sha256'):
        q.sha(cfg[key])
    return path,cfg


def load_host(config,pin):
    """Load one legacy task or a host-pinned queue manifest; never accept client paths."""
    host_path,doc=review.pinned(config,pin,MAX_QUEUE_CONFIG)
    if isinstance(doc,dict) and doc.get('schema')==SCHEMA:
        task_path,cfg=load(host_path,pin)
        return host_path,[{'path':task_path,'pin':pin,'cfg':cfg}]
    require(isinstance(doc,dict) and set(doc)=={'schema','tasks'}
            and doc['schema']==QUEUE_SCHEMA and isinstance(doc['tasks'],list)
            and 1<=len(doc['tasks'])<=MAX_QUEUE_TASKS,'Invalid host DECTE queue')
    tasks=[]
    paths=set()
    packages=set()
    output_root=None
    for item in doc['tasks']:
        require(isinstance(item,dict) and set(item)=={'task','task_sha256'}
                and isinstance(item['task'],str),'Invalid queue task reference')
        q.sha(item['task_sha256'])
        task_path=manager.canonical(item['task'])
        require(task_path!=host_path and not manager.overlap(task_path,host_path)
                and task_path not in paths,'Repeated or overlapping queue task path')
        task_path,cfg=load(task_path,item['task_sha256'])
        require(not manager.overlap(host_path,cfg['output_root'])
                and not any(manager.overlap(host_path,cfg[key]) for key in
                    ('xml','audio','alignment','receipt','package')),
                'Keep queue manifest separate from review inputs and output')
        if output_root is None:
            output_root=cfg['output_root']
        require(cfg['output_root']==output_root,'All queue tasks must share one private output root')
        require(cfg['package_sha256'] not in packages,'Repeated queue package')
        paths.add(task_path);packages.add(cfg['package_sha256'])
        tasks.append({'path':task_path,'pin':item['task_sha256'],'cfg':cfg})
    return host_path,tasks


def build_queue(task_directory,output):
    """Create a pinned queue from explicitly provisioned task configs in one directory."""
    root=manager.canonical(task_directory,directory=True)
    output=manager.canonical(output,missing=True)
    require(not manager.overlap(root,output),'Keep queue manifest outside the task-config directory')
    paths=sorted(root.glob('*.task.json'),key=lambda path:path.name)
    require(1<=len(paths)<=MAX_QUEUE_TASKS,'Require 1–256 task configs')
    tasks=[]
    packages=set()
    output_root=None
    for candidate in paths:
        task_path=manager.canonical(candidate)
        task_pin=cv.file_sha(task_path)
        _,cfg=load(task_path,task_pin)
        require(not manager.overlap(output,cfg['output_root'])
                and not any(manager.overlap(output,cfg[key]) for key in
                    ('xml','audio','alignment','receipt','package')),
                'Keep queue manifest separate from task inputs and output')
        if output_root is None:
            output_root=cfg['output_root']
        require(cfg['output_root']==output_root,'All task configs must share one private output root')
        require(cfg['package_sha256'] not in packages,'Repeated queue package')
        packages.add(cfg['package_sha256'])
        tasks.append({'task':str(task_path),'task_sha256':task_pin})
    manifest={'schema':QUEUE_SCHEMA,'tasks':tasks}
    require(len(encoded(manifest))<=MAX_QUEUE_CONFIG,'Queue manifest exceeds byte budget')
    write_jsonl(output,[manifest])
    return {'queue_path':str(output),'queue_sha256':cv.file_sha(output),
            'tasks':len(tasks),'training_authorized':False}




def queue_context(entry,cache):
    """Resolve one task against pinned publisher, analysis, package and review evidence."""
    cfg=entry['cfg']
    _,meta=review.pinned(cfg['package']/'package.json',cfg['package_sha256'],
                         interval_analysis.MAX_RECEIPT)
    alignment_key=(cfg['alignment'],cfg['alignment_sha256'])
    if cache.get('alignment_key')!=alignment_key:
        _,cache['alignment']=review.pinned(cfg['alignment'],cfg['alignment_sha256'],
                                           interval_analysis.MAX_RECEIPT)
        cache['alignment_key']=alignment_key
    report_key=(cfg['receipt'],cfg['analysis_sha256'])
    if cache.get('report_key')!=report_key:
        _,cache['report']=review.pinned(cfg['receipt'],cfg['analysis_sha256'],
                                       interval_analysis.MAX_RECEIPT)
        cache['report_key']=report_key
    alignment,report=cache['alignment'],cache['report']
    require(isinstance(meta,dict) and meta.get('schema')==review.PACKAGE
            and meta.get('alignment_sha256')==cfg['alignment_sha256']
            and meta.get('analysis_sha256')==cfg['analysis_sha256']
            and isinstance(alignment,dict) and alignment.get('schema')==alignment_import.SCHEMA
            and alignment.get('publisher')==alignment_import.SOURCE
            and isinstance(alignment.get('regional_lead'),str)
            and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}',alignment['regional_lead'])
            and isinstance(alignment.get('interview'),str)
            and alignment_import.INTERVIEW.fullmatch(alignment['interview'])
            and isinstance(alignment.get('intervals'),list)
            and isinstance(report,dict) and report.get('schema')==interval_analysis.SCHEMA
            and report.get('publisher')==alignment_import.SOURCE
            and report.get('alignment_sha256')==cfg['alignment_sha256']
            and report.get('audio_sha256')==alignment.get('audio_sha256')
            and report.get('tei_sha256')==alignment.get('tei_sha256')
            and isinstance(report.get('results'),list),'Queue source provenance differs')
    interval_index,proposal_index=meta.get('interval_index'),meta.get('proposal_index')
    require(type(interval_index) is int and 0<=interval_index<len(alignment['intervals'])
            and type(proposal_index) is int and proposal_index>=0,'Invalid queue proposal locator')
    publisher=alignment['intervals'][interval_index]
    rows=[row for row in report['results'] if isinstance(row,dict)
          and row.get('interval_index')==interval_index]
    require(len(rows)==1,'Missing or repeated queue analysis interval')
    row=rows[0]
    proposals=row.get('proposals')
    require(isinstance(proposals,list) and proposal_index<len(proposals)
            and row.get('publisher_interval_sha256')==q.digest(publisher)
            and row.get('publisher_speaker_count')==publisher.get('speaker_count')
            and row.get('publisher_flags')==publisher.get('flags')
            and meta.get('publisher_interval_sha256')==q.digest(publisher)
            and meta.get('observation_sha256')==row.get('observation_sha256')
            and meta.get('proposal_sha256')==q.digest(proposals[proposal_index]),
            'Queue package differs from pinned publisher/analysis evidence')
    observation=row.get('observation')
    require(isinstance(observation,dict) and row.get('observation_sha256')==q.digest(observation),
            'Queue acoustic observation digest differs')
    asr=observation.get('asr') if isinstance(observation,dict) else None
    words=asr.get('words') if isinstance(asr,dict) else None
    proposal=proposals[proposal_index]
    indices=proposal.get('word_indices')
    require(isinstance(words,list) and isinstance(indices,list)
            and all(type(i) is int and 0<=i<len(words) for i in indices)
            and all(isinstance(words[i],dict) and isinstance(words[i].get('text'),str) for i in indices),
            'Queue hypothesis locator differs')
    hypothesis=' '.join(words[i]['text'] for i in indices)
    speaker_count=publisher.get('speaker_count')
    require(type(speaker_count) is int and 0<=speaker_count<=100
            and isinstance(publisher.get('flags'),list)
            and all(isinstance(flag,str) for flag in publisher['flags']),
            'Invalid publisher speaker count or flags')
    speaker_band='none' if speaker_count==0 else 'one' if speaker_count==1 else 'multiple'
    state=review_state(cfg,meta,hypothesis)
    status=('reviewed' if state['receipt'] is not None else
            'submission-recovery' if state['annotation'] is not None or
                state['draft'] is not None and state['draft'].get('pending') else
            'saved-draft' if state['draft'] is not None else 'awaiting-review')
    return {'cfg':cfg,'meta':meta,'alignment':alignment,'report':report,
            'publisher':publisher,'analysis_row':row,'proposal':proposal,
            'observation':observation,'hypothesis':hypothesis,'state':state,
            'speaker_count':speaker_count,'speaker_band':speaker_band,'status':status,
            'interval_index':interval_index,'proposal_index':proposal_index}


def queue_metadata(entry,cache):
    context=queue_context(entry,cache)
    cfg=context['cfg'];meta=context['meta'];alignment=context['alignment']
    publisher=context['publisher'];state=context['state']
    return {'package_sha256':cfg['package_sha256'],'interview':alignment['interview'],
            'regional_lead':alignment['regional_lead'],'speaker_count':context['speaker_count'],
            'speaker_band':context['speaker_band'],'publisher_flags':publisher['flags'],
            'interval_index':context['interval_index'],'proposal_index':context['proposal_index'],
            'duration_seconds':round((meta['end']-meta['start'])/meta['source']['rate'],3),
            'status':context['status'],'draft_sha256':state['draft_sha256'],
            'review_sha256':None if state['receipt'] is None else state['receipt']['review_sha256']}




def queue_view(tasks):
    # Group adjacent packages from the same recording so a large analysis receipt
    # is decoded once, without retaining hundreds of full reports in memory.
    ordered=sorted(tasks,key=lambda entry:(str(entry['cfg']['alignment']),
        entry['cfg']['alignment_sha256'],str(entry['cfg']['receipt']),entry['cfg']['analysis_sha256']))
    cache={}
    rows=[queue_metadata(entry,cache) for entry in ordered]
    # Recheck every unique metadata pin after the snapshot is assembled. Audio
    # is deliberately not read here; full source replay occurs when a task opens.
    checked=set()
    for entry in tasks:
        cfg=entry['cfg']
        for path,pin in ((cfg['alignment'],cfg['alignment_sha256']),
                         (cfg['receipt'],cfg['analysis_sha256']),
                         (cfg['package']/'package.json',cfg['package_sha256'])):
            key=(path,pin)
            if key not in checked:
                require(cv.file_sha(path)==pin,'Queue metadata changed while listing')
                checked.add(key)
    dimensions=('regional_lead','speaker_band','interview')
    coverage={}
    for dimension in dimensions:
        groups={}
        for row in rows:
            key=row[dimension]
            group=groups.setdefault(key,{'total':0,'reviewed':0})
            group['total']+=1
            group['reviewed']+=row['status']=='reviewed'
        coverage[dimension]=[
            {'key':key,**value,'fraction':value['reviewed']/value['total']}
            for key,value in sorted(groups.items())]
    fractions={dimension:{item['key']:item['fraction'] for item in coverage[dimension]}
               for dimension in dimensions}
    rank={'submission-recovery':0,'saved-draft':1,'awaiting-review':2,'reviewed':3}
    for row in rows:
        ratios=[fractions[d][row[d]] for d in dimensions]
        row['coverage_gap']=round(sum(1-ratio for ratio in ratios),6)
        if row['status']=='submission-recovery':
            row['priority_reason']='Recover interrupted submission'
        elif row['status']=='saved-draft':
            row['priority_reason']='Resume saved draft'
        elif row['status']=='reviewed':
            row['priority_reason']='Already reviewed; source replay on open'
        else:
            weakest=min(ratios)
            labels=[]
            if fractions['regional_lead'][row['regional_lead']]==weakest:
                labels.append('regional lead '+row['regional_lead'])
            if fractions['speaker_band'][row['speaker_band']]==weakest:
                labels.append(row['speaker_band']+'-speaker intervals')
            if fractions['interview'][row['interview']]==weakest:
                labels.append('interview '+row['interview'])
            row['priority_reason']='Fill under-reviewed coverage: '+', '.join(labels)
    rows.sort(key=lambda row:(rank[row['status']],-row['coverage_gap'],
                              row['interview'],row['interval_index'],row['proposal_index']))
    for index,row in enumerate(rows,1):
        row['priority']=index
    return {'schema':QUEUE_VIEW,'tasks':rows,'coverage':coverage,
            'regional_lead_is_accent_confirmation':False,
            'training_authorized':False}




def _intersection_frames(start,end,row):
    return max(0,min(end,row['end'])-max(start,row['start']))


def _quality_attention(context):
    """Summarise only explicit, source-clock observations; no quality pass/fail gate."""
    obs=context['observation'];meta=context['meta']
    # Follow-up triage covers the whole publisher interval, not only the
    # single-speaker proposal that was selected for the initial blind review.
    start,end=meta['source']['start'],meta['source']['end']
    diar=obs['diarization'].get('intervals',[])
    overlap_frames=sum(_intersection_frames(start,end,row) for row in diar
                       if row.get('activity')=='overlap-detected')
    no_activity_frames=sum(_intersection_frames(start,end,row) for row in diar
                           if row.get('activity')=='no-activity-detected')
    waveform=obs.get('waveform') if isinstance(obs.get('waveform'),list) else []
    measured_frames=clipped_frames=0.0
    for row in waveform:
        frames=_intersection_frames(start,end,row)
        fraction=row.get('clipped_frame_fraction')
        if frames and type(fraction) in (int,float) and math.isfinite(fraction) and 0<=fraction<=1:
            measured_frames+=frames
            clipped_frames+=frames*fraction
    clipped_fraction=None if not measured_frames else clipped_frames/measured_frames
    event_attention_frames=0
    for row in obs['events'].get('intervals',[]):
        scores=row.get('scores',{})
        if (scores.get('Speech',1)<.65 or max(scores.get('Music',0),scores.get('Singing',0))>.20):
            event_attention_frames+=_intersection_frames(start,end,row)
    quality=obs.get('quality')
    quality_status='not-analysed' if quality is None else quality.get('status','invalid')
    quality_count=0 if quality is None else len(quality.get('intervals',[]))
    return {'overlap_frames':overlap_frames,'no_activity_frames':no_activity_frames,
            'clipped_fraction':None if clipped_fraction is None else round(clipped_fraction,8),
            'event_attention_frames':event_attention_frames,
            'quality_status':quality_status,'quality_context_count':quality_count,
            'asr_flags':list(obs['asr'].get('flags',[]))}


def quality_queue(tasks):
    ordered=sorted(tasks,key=lambda entry:(str(entry['cfg']['alignment']),
        entry['cfg']['alignment_sha256'],str(entry['cfg']['receipt']),entry['cfg']['analysis_sha256']))
    cache={};items=[]
    for entry in ordered:
        context=queue_context(entry,cache)
        state=context['state']
        if state['receipt'] is None:
            continue
        annotation_pin=state['receipt']['annotation_sha256']
        receipt=review.reference_receipt(context['meta'],state['annotation'],
            context['hypothesis'],package_sha256=entry['cfg']['package_sha256'],
            annotation_sha256=annotation_pin)
        metrics=_quality_attention(context)
        decision=receipt['decision']
        wer=receipt['reference_word_error_rate']
        duration=max(1,context['meta']['source']['end']-context['meta']['source']['start'])
        overlap_fraction=metrics['overlap_frames']/duration
        event_fraction=metrics['event_attention_frames']/duration
        clipped=metrics['clipped_fraction'] or 0.0
        score=0;reasons=[]
        if decision=='uncertain':
            score+=100;reasons.append('Independent listener marked the clip uncertain')
        elif decision=='usable-for-further-review':
            score+=30;reasons.append('Human-approved for further review, not training')
        else:
            reasons.append('Independent listener rejected this clip')
        if wer is not None:
            if wer>=.50:score+=40;reasons.append(f'Large human/ASR disagreement ({wer:.0%} WER)')
            elif wer>=.25:score+=25;reasons.append(f'Human/ASR disagreement ({wer:.0%} WER)')
            elif wer>=.10:score+=10;reasons.append(f'Some human/ASR disagreement ({wer:.0%} WER)')
        if overlap_fraction>0:
            score+=20 if overlap_fraction>=.10 else 10
            reasons.append('Speaker overlap detected in the publisher interval')
        if clipped>=.01:
            score+=20;reasons.append('Clipped native frames observed')
        elif clipped>0:
            score+=5;reasons.append('Some clipped native frames observed')
        if event_fraction>=.20:
            score+=15;reasons.append('Speech/music event scores need attention')
        elif event_fraction>0:
            score+=5;reasons.append('Speech/music event scores contain caution intervals')
        if metrics['asr_flags']:
            score+=15;reasons.append('StemLab ASR reported timing or decoding flags')
        if metrics['quality_status']!='estimated':
            score+=5;reasons.append('No perceptual quality estimate available')
        followup=decision!='reject'
        if not followup:
            score=0
        items.append({'package_sha256':entry['cfg']['package_sha256'],
            'interview':context['alignment']['interview'],
            'regional_lead':context['alignment']['regional_lead'],
            'interval_index':context['interval_index'],'proposal_index':context['proposal_index'],
            'decision':decision,'reference_word_error_rate':wer,
            'reference_words':receipt['reference_words'],
            'hypothesis_words':len(q.tokens(context['hypothesis'])) if context['hypothesis'] else 0,
            'quality_status':metrics['quality_status'],
            'quality_context_count':metrics['quality_context_count'],
            'overlap_seconds':round(metrics['overlap_frames']/context['meta']['source']['rate'],3),
            'clipped_fraction':metrics['clipped_fraction'],
            'event_attention_seconds':round(metrics['event_attention_frames']/context['meta']['source']['rate'],3),
            'asr_flags':metrics['asr_flags'],'additional_review':followup,
            'priority_score':score,'priority_reason':'; '.join(reasons),
            'review_sha256':state['receipt']['review_sha256'],
            'training_eligible':False,'training_authorized':False})
    items.sort(key=lambda row:(not row['additional_review'],-row['priority_score'],
                              row['interview'],row['interval_index'],row['proposal_index']))
    for i,row in enumerate(items,1):
        row['priority']=i
    checked=set()
    for entry in tasks:
        cfg=entry['cfg']
        for source,pin in ((cfg['alignment'],cfg['alignment_sha256']),
                           (cfg['receipt'],cfg['analysis_sha256']),
                           (cfg['package']/'package.json',cfg['package_sha256'])):
            key=(source,pin)
            if key not in checked:
                require(cv.file_sha(source)==pin,'Quality queue metadata changed while listing')
                checked.add(key)
    return {'schema':QUALITY_QUEUE,'items':items,'completed':len(items),
            'additional_review_required':sum(item['additional_review'] for item in items),
            'training_authorized':False}


def _word_tokens(words,*,hypothesis):
    result=[]
    for word in words:
        text=word.get('text')
        if not isinstance(text,str):
            raise ValueError('Invalid transcript token')
        tokens=re.findall(r"[^\\W_]+(?:['’][^\\W_]+)*",text.casefold(),re.UNICODE)
        if hypothesis:
            for token in tokens:
                result.append({'text':token.replace('’',"'"),'start':word['start'],
                    'end':word['end'],'confidence':word.get('confidence'),
                    'anonymous_cluster':word.get('anonymous_cluster')})
        else:
            require(len(tokens)==1,'Independent annotation must contain one normalized word')
            result.append({'text':tokens[0].replace('’',"'"),'start':word['start'],'end':word['end']})
    require(len(result)<=500,'Transcript comparison exceeds word budget')
    return result


def _word_alignment(reference,hypothesis):
    """Deterministic Levenshtein traceback with native-clock word evidence."""
    a,b=reference,hypothesis
    n,m=len(a),len(b)
    previous=list(range(m+1));trace=[]
    for i in range(1,n+1):
        current=[i];directions=[]
        for j in range(1,m+1):
            cost=0 if a[i-1]['text']==b[j-1]['text'] else 1
            options=(previous[j-1]+cost,previous[j]+1,current[j-1]+1)
            value=min(options)
            current.append(value)
            directions.append(0 if options[0]==value else 1 if options[1]==value else 2)
        trace.append(directions);previous=current
    rows=[];i=n;j=m
    while i or j:
        if i and j and trace[i-1][j-1]==0:
            same=a[i-1]['text']==b[j-1]['text']
            rows.append({'kind':'match' if same else 'substitution',
                         'human':a[i-1],'stemlab':b[j-1]})
            i-=1;j-=1
        elif i and (j==0 or trace[i-1][j-1]==1):
            rows.append({'kind':'deletion','human':a[i-1],'stemlab':None});i-=1
        else:
            rows.append({'kind':'insertion','human':None,'stemlab':b[j-1]});j-=1
    rows.reverse()
    return rows


def quality_detail(entry,host_path,host_pin):
    cfg=entry['cfg']
    # This is the first operation that exposes machine hypotheses. It requires
    # a completed independent review and replays all source/package bytes.
    meta,_,hypothesis=replay(cfg)
    state=review_state(cfg,meta,hypothesis)
    require(state['receipt'] is not None and state['annotation'] is not None,
            'Post-listening analysis requires a completed independent review')
    annotation_pin=state['receipt']['annotation_sha256']
    receipt=review.reference_receipt(meta,state['annotation'],hypothesis,
        package_sha256=cfg['package_sha256'],annotation_sha256=annotation_pin)
    _,report=review.pinned(cfg['receipt'],cfg['analysis_sha256'],interval_analysis.MAX_RECEIPT)
    rows=[row for row in report['results'] if row.get('interval_index')==meta['interval_index']]
    require(len(rows)==1,'Missing post-listening analysis interval')
    row=rows[0];obs=row['observation'];proposal=row['proposals'][meta['proposal_index']]
    indices=proposal['word_indices']
    asr_source=[obs['asr']['words'][i] for i in indices]
    asr_words=_word_tokens(asr_source,hypothesis=True)
    human_words=_word_tokens(state['annotation']['words'],hypothesis=False)
    comparison=_word_alignment(human_words,asr_words)
    start,end=meta['start'],meta['end']
    def focus(rows,include_context=False):
        result=[]
        for source in rows:
            overlap=_intersection_frames(start,end,source)
            if overlap or include_context:
                result.append({**source,'focus_overlap_frames':overlap})
        return result
    quality=obs.get('quality')
    _,alignment=review.pinned(cfg['alignment'],cfg['alignment_sha256'],interval_analysis.MAX_RECEIPT)
    publisher=alignment['intervals'][meta['interval_index']]
    blockers=[
        'Publisher alignment explicitly marks this source as training-ineligible and unauthorised.',
        'The analysis report is research-only and does not authorise training.',
        'The independent review receipt does not authorise training.',
        'No affirmative training handoff permission is present in these pinned records.'
    ]
    detail={'schema':QUALITY_DETAIL,'package_sha256':cfg['package_sha256'],
        'interview':alignment['interview'],'regional_lead':alignment['regional_lead'],
        'publisher_speaker_count':publisher['speaker_count'],'publisher_flags':publisher['flags'],
        'source':{'rate':meta['source']['rate'],'channels':meta['source']['channels'],
            'publisher_start':meta['source']['start'],'publisher_end':meta['source']['end'],
            'clip_start':start,'clip_end':end,'clip_frames':end-start,
            'pcm_sha256':meta['pcm_sha256'],'wav_sha256':meta['wav_sha256'],
            'analysis_sha256':cfg['analysis_sha256'],'alignment_sha256':cfg['alignment_sha256'],
            'observation_sha256':meta['observation_sha256']},
        'review':{'decision':receipt['decision'],'reference_word_error_rate':receipt['reference_word_error_rate'],
            'reference_words':receipt['reference_words'],'hypothesis_words':len(asr_words),
            'annotation_sha256':annotation_pin,'review_sha256':state['receipt']['review_sha256'],
            'independence_basis':receipt['independence_basis']},
        'human_words':human_words,'stemlab_words':asr_words,'comparison':comparison,
        'acoustics':{'waveform':focus(obs.get('waveform',[])),
            'events':focus(obs['events'].get('intervals',[])),
            'diarization':focus(obs['diarization'].get('intervals',[]),include_context=True),
            'quality':None if quality is None else {
                'status':quality['status'],'intervals':focus(quality.get('intervals',[])),
                'provenance':quality.get('provenance'),
                'calibrated_quality_verified':False},
            'asr_flags':obs['asr'].get('flags',[]),
            'event_provenance':obs['events'].get('provenance'),
            'asr_provenance':obs['asr'].get('provenance'),
            'diarization_provenance':obs['diarization'].get('provenance'),
            'analysis':obs.get('analysis')},
        'proposal':{'anonymous_cluster':proposal['anonymous_cluster'],
            'speaker_verified':False,'alignment_verified':False},
        'training_handoff':{'allowed':False,'training_eligible':False,
            'training_authorized':False,'blockers':blockers}}
    require(cv.file_sha(host_path)==host_pin and cv.file_sha(entry['path'])==entry['pin'],
            'Host review queue or task changed')
    # Re-read completion evidence after assembling the response to avoid mixing
    # an old annotation with a newly replaced receipt.
    final=review_state(cfg,meta,hypothesis)
    require(final['receipt']==state['receipt'] and final['annotation']==state['annotation'],
            'Independent review changed while assembling quality detail')
    return detail




def replay(cfg):
    pkg=cfg['package']
    _,meta=review.pinned(pkg/'package.json',cfg['package_sha256'],review.analysis.MAX_RECEIPT)
    require(isinstance(meta,dict) and meta.get('schema')==review.PACKAGE,'Invalid listening package')
    expected,pcm,hypothesis,_,unchanged=review.source(cfg['xml'],cfg['audio'],cfg['alignment'],cfg['receipt'],
        alignment_sha256=cfg['alignment_sha256'],analysis_sha256=cfg['analysis_sha256'],
        interval_index=meta['interval_index'],proposal_index=meta['proposal_index'])
    wav=manager.canonical(pkg/'clip.wav')
    with wav.open('rb') as stream:
        data=stream.read(MAX_WAV+1)
    require(44<=len(data)<=MAX_WAV,'Review WAV outside panel budget')
    expected['wav_sha256']=cv.sha(data)
    require(meta==expected,'Listening package differs from source replay')
    with wave.open(io.BytesIO(data),'rb') as reader:
        require(reader.getcomptype()=='NONE' and reader.getsampwidth()==2
                and (reader.getframerate(),reader.getnchannels(),reader.getnframes())==
                    (meta['source']['rate'],meta['source']['channels'],meta['end']-meta['start'])
                and reader.readframes(reader.getnframes())==pcm,'Listening audio differs')
    unchanged()
    require(cv.file_sha(pkg/'package.json')==cfg['package_sha256']
            and cv.file_sha(wav)==meta['wav_sha256'],'Listening package changed')
    return meta,data,hypothesis


def waveform(data):
    with wave.open(io.BytesIO(data),'rb') as audio:
        frames,channels=audio.getnframes(),audio.getnchannels()
        step=max(1,(frames+511)//512)
        out=[]
        for start in range(0,frames,step):
            count=min(step,frames-start)
            pcm=array('h',audio.readframes(count))
            if sys.byteorder!='little':
                pcm.byteswap()
            require(len(pcm)==count*channels,'Truncated waveform')
            out.append([min(pcm)/32768,max(pcm)/32768])
        return out


DRAFT='gobshite.decte-panel-draft.v1'


def draft_annotation(draft,meta,hypothesis,package_pin):
    require(isinstance(draft,dict) and set(draft)=={'schema','package_sha256','words','decision','evidence','pending'}
            and draft['schema']==DRAFT and draft['package_sha256']==package_pin
            and isinstance(draft['words'],list) and len(draft['words'])<=500
            and draft['decision'] in ('','usable-for-further-review','reject','uncertain')
            and isinstance(draft['evidence'],str) and len(draft['evidence'])<=64
            and type(draft['pending']) is bool,'Invalid package-bound draft')
    for row in draft['words']:
        require(isinstance(row,dict) and set(row)=={'text','start','end'}
                and isinstance(row['text'],str) and len(row['text'])<=100
                and not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff]',row['text'])
                and all(isinstance(row[k],str) and re.fullmatch(r'[0-9]{0,15}',row[k])
                        for k in ('start','end')),'Invalid draft word')
    if not draft['pending']:
        return None
    require(all(row['start'] and row['end'] for row in draft['words']),'Incomplete submission intent')
    annotation={'schema':review.ANNOTATION,'package_sha256':package_pin,
                'listening_evidence_sha256':draft['evidence'],'independent_of_asr':True,
                'decision':draft['decision'],'words':[{**row,'start':int(row['start']),
                                                       'end':int(row['end'])} for row in draft['words']]}
    review.reference_receipt(meta,annotation,hypothesis,package_sha256=package_pin,
                             annotation_sha256=cv.sha(encoded(annotation)))
    return annotation


def encoded(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True)+'\n').encode()


def exists(path):
    return path.exists() or path.is_symlink() or path.is_junction()


def read_local(path,limit):
    if not exists(path):
        return None,None
    path=manager.canonical(path)
    with path.open('rb') as stream:
        raw=stream.read(limit+1)
    require(0<len(raw)<=limit,'Stored review evidence outside budget')
    pin=cv.sha(raw)
    _,obj=review.pinned(path,pin,limit)
    return pin,obj


def review_state(cfg,meta,hypothesis):
    root=cfg['output_root']
    pin=cfg['package_sha256']
    draft_pin,draft=read_local(root/(pin+'.draft.json'),MAX_BODY)
    intent=draft_annotation(draft,meta,hypothesis,pin) if draft is not None else None
    annotation_pin,annotation=read_local(root/(pin+'.annotation.json'),review.MAX_ANNOTATION)
    receipt_pin,receipt=read_local(root/(pin+'.review.json'),65536)
    require(all((p is None)==(v is None) for p,v in ((draft_pin,draft),
                (annotation_pin,annotation),(receipt_pin,receipt)))
            and (receipt is None or annotation is not None),'Invalid or orphan review evidence')
    if annotation is not None:
        expected=review.reference_receipt(meta,annotation,hypothesis,package_sha256=pin,
                                         annotation_sha256=annotation_pin)
        require(intent is None or intent==annotation,'Stored submission intent conflicts')
        require(receipt is None or receipt==expected,'Stored review receipt differs')
        intent=annotation
    return {'package_sha256':pin,'draft_sha256':draft_pin,'draft':draft,
            'annotation':intent,'receipt':None if receipt is None else {
                'package_sha256':pin,'annotation_sha256':annotation_pin,'review_sha256':receipt_pin,
                'decision':receipt['decision'],'reference_words':receipt['reference_words'],
                'training_authorized':False},'training_authorized':False}


def dispatch(config,pin,req):
    host_path,tasks=load_host(config,pin)
    require(isinstance(req,dict),'Invalid request')
    op=req.get('operation')
    if op=='decte-queue':
        require(set(req)=={'operation'},'Invalid queue request')
        result=queue_view(tasks)
        require(cv.file_sha(host_path)==pin,'Host review queue changed')
        for entry in tasks:
            require(cv.file_sha(entry['path'])==entry['pin'],'Host review task changed')
        return result
    if op=='decte-quality-queue':
        require(set(req)=={'operation'},'Invalid post-listening queue request')
        result=quality_queue(tasks)
        require(cv.file_sha(host_path)==pin,'Host review queue changed')
        for entry in tasks:
            require(cv.file_sha(entry['path'])==entry['pin'],'Host review task changed')
        return result
    if op=='decte-quality-detail':
        require(set(req)=={'operation','package_sha256'},'Invalid post-listening detail request')
        q.sha(req['package_sha256'])
        entry=next((item for item in tasks
                    if item['cfg']['package_sha256']==req['package_sha256']),None)
        require(entry is not None,'Package is not in the host review queue')
        return quality_detail(entry,host_path,pin)
    if op=='decte-task' and set(req)=={'operation'}:
        require(len(tasks)==1,'Select a package from the review queue')
        entry=tasks[0]
    else:
        require(op in ('decte-task','decte-detail','decte-audio','decte-submit',
                       'decte-draft-load','decte-draft-save')
                and 'package_sha256' in req,'Unknown or stale task request')
        entry=next((item for item in tasks
                    if item['cfg']['package_sha256']==req['package_sha256']),None)
        require(entry is not None,'Package is not in the host review queue')
    cfg=entry['cfg']
    expected={'operation'} if op=='decte-task' and set(req)=={'operation'} else {'operation','package_sha256'}
    if op=='decte-submit':
        expected.add('annotation')
    if op=='decte-draft-save':
        expected.update(('draft','expected_sha256'))
    require(set(req)==expected,'Unknown or stale task request')
    meta,data,hypothesis=replay(cfg)
    def guard():
        require(cv.file_sha(host_path)==pin and cv.file_sha(entry['path'])==entry['pin'],
                'Host review queue or task changed')
    guard()
    if op=='decte-audio':
        return {'wav_base64':base64.b64encode(data).decode('ascii')}
    if op in ('decte-task','decte-detail'):
        result={'package_sha256':cfg['package_sha256'],'wav_sha256':meta['wav_sha256'],
                'rate':meta['source']['rate'],'channels':meta['source']['channels'],
                'start':meta['start'],'end':meta['end'],'frames':meta['end']-meta['start'],
                'training_authorized':False}
        if op=='decte-detail':
            result['waveform']=waveform(data)
        guard()
        return result
    # Serialize draft revisions and final submissions across bridge processes.
    from .daemon import Lease
    lock=manager.canonical(cfg['output_root']/(cfg['package_sha256']+'.lock'),missing=True)
    with Lease(lock):
        guard()
        state=review_state(cfg,meta,hypothesis)
        if op=='decte-draft-load':
            return state
        if op=='decte-draft-save':
            if req['expected_sha256'] is not None:
                q.sha(req['expected_sha256'])
            draft=req['draft']
            draft_annotation(draft,meta,hypothesis,cfg['package_sha256'])
            raw=encoded(draft)
            require(len(raw)<=MAX_BODY,'Draft exceeds byte budget')
            desired=cv.sha(raw)
            if desired==state['draft_sha256']:
                require(state['draft']==draft,'Draft digest differs')
                return state
            require(state['annotation'] is None and state['receipt'] is None
                    and req['expected_sha256']==state['draft_sha256'],'Stale or locked draft revision')
            guard()
            write_jsonl(cfg['output_root']/(cfg['package_sha256']+'.draft.json'),[draft],
                        overwrite=state['draft_sha256'] is not None)
            saved=review_state(cfg,meta,hypothesis)
            require(saved['draft_sha256']==desired,'Draft write differs')
            guard()
            return saved
        require(state['annotation'] is None or state['annotation']==req['annotation'],
                'Submission differs from stored intent')
        ref=req['annotation']
        raw=encoded(ref)
        require(len(raw)<=review.MAX_ANNOTATION,'Annotation outside budget')
        ref_pin=cv.sha(raw)
        receipt=review.reference_receipt(meta,ref,hypothesis,
            package_sha256=cfg['package_sha256'],annotation_sha256=ref_pin)
        root=cfg['output_root']
        annotation=root/(cfg['package_sha256']+'.annotation.json')
        output=root/(cfg['package_sha256']+'.review.json')
        guard()
        if exists(annotation):
            _,prior=review.pinned(annotation,ref_pin,review.MAX_ANNOTATION)
            require(prior==ref,'Conflicting submitted annotation')
        else:
            write_jsonl(annotation,[ref])
        if exists(output):
            output=manager.canonical(output)
            require(cv.read_json(output,65536)==receipt,'Conflicting review receipt')
        else:
            saved=review.review(cfg['xml'],cfg['audio'],cfg['alignment'],cfg['receipt'],
                cfg['package'],annotation,output,alignment_sha256=cfg['alignment_sha256'],
                analysis_sha256=cfg['analysis_sha256'],package_sha256=cfg['package_sha256'],
                annotation_sha256=ref_pin,acknowledge=True)
            require(saved==receipt,'Review receipt replay differs')
        guard()
        return {'package_sha256':cfg['package_sha256'],'annotation_sha256':ref_pin,
                'review_sha256':cv.file_sha(output),'decision':receipt['decision'],
                'reference_words':receipt['reference_words'],'training_authorized':False}


def main():
    try:
        raw=sys.stdin.buffer.read(MAX_BODY+1)
        require(len(raw)<=MAX_BODY,'Request too large')
        req=json.loads(raw)
        result=dispatch(os.environ['GOBSHITE_PANEL_DECTE_TASK'],
                        os.environ['GOBSHITE_PANEL_DECTE_TASK_SHA256'],req)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')))
        return 0
    except Exception:
        print('DECTE review unavailable',file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
