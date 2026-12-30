"""Private Speech Accent Archive benchmark preparation and local inference.

No download, demographic scraping, admission to a training corpus or automatic
reference labelling. The operator supplies lawfully obtained files, an explicit
selection and independently annotated native word bounds.
"""
import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import re
import wave

from . import synthesis_pronunciation_qualification as qual
from . import synthesis_qualification as q
from .synthesis_audio import Block

SELECTION='gobshite.saa-reference-selection.v1'
PREPARED='gobshite.saa-reference-prepared.v1'
PASSAGE_PREPARED='gobshite.saa-reference-prepared.v2'
ANNOTATIONS='gobshite.saa-reference-annotations.v1'
PASSAGE_ANNOTATIONS='gobshite.saa-reference-annotations.v2'
CONFIG='gobshite.saa-reference-analysis.v1'
SOURCE='https://accent.gmu.edu/download/'
LICENSE='https://creativecommons.org/licenses/by-nc-sa/4.0/'
MAX_ITEMS=32
MAX_AUDIO=64*1024**2
MAX_TRANSCRIPT=128*1024
IDENT=re.compile(r'[a-z0-9][a-z0-9-]{0,63}')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def local(path, directory=False):
    path=Path(path)
    if (not path.is_absolute() or path.resolve()!=path or path.is_symlink()
            or path.is_junction() or not (path.is_dir() if directory else path.is_file())):
        raise ValueError('Require canonical existing local file or directory')
    return path


def relative(root,name):
    if not isinstance(name,str) or not 1<=len(name)<=512:
        raise ValueError('Invalid relative archive file')
    path=Path(name)
    if path.is_absolute() or '..' in path.parts or not path.parts:
        raise ValueError('Archive path must remain below the input root')
    candidate=local(root/path)
    if not candidate.is_relative_to(root):
        raise ValueError('Archive path escapes input root')
    return candidate


def read(path,limit):
    with path.open('rb') as stream:
        raw=stream.read(limit+1)
    if not 0<len(raw)<=limit:
        raise ValueError('Input outside byte budget')
    return raw


def wav(root,name):
    path=relative(root,name)
    if path.suffix.lower()!='.wav':
        raise ValueError('Provide a local decoded PCM16 WAV for annotation')
    raw=read(path,MAX_AUDIO)
    with wave.open(io.BytesIO(raw),'rb') as stream:
        rate,channels,frames=stream.getframerate(),stream.getnchannels(),stream.getnframes()
        if (stream.getcomptype()!='NONE' or stream.getsampwidth()!=2
                or not 8000<=rate<=96000 or channels not in (1,2)
                or not 3*rate<=frames<=90*rate):
            raise ValueError('Require 3–90 s mono/stereo PCM16 WAV at 8–96 kHz')
        pcm=stream.readframes(frames)
        if len(pcm)!=frames*channels*2:
            raise ValueError('Incomplete reference PCM')
    return {'wav_sha256':digest(raw),'pcm_sha256':digest(pcm),'rate':rate,
            'channels':channels,'frames':frames},pcm


def source_audio(root,item):
    original=relative(root,item['source_audio'])
    if original.suffix.lower() not in ('.flac','.mp3'):
        raise ValueError('Retain the original local archive FLAC or MP3')
    if digest(read(original,MAX_AUDIO))!=q.sha(item['source_audio_sha256']):
        raise ValueError('Original archive audio digest differs')


def prepare(root,selection,*,benchmark=qual.PASSAGE_BENCHMARK):
    if benchmark not in ('goat-v1',qual.PASSAGE_BENCHMARK):
        raise ValueError('Unknown archive benchmark')
    passage=benchmark==qual.PASSAGE_BENCHMARK
    root=local(root,True)
    if (not isinstance(selection,dict) or set(selection)!={'schema','rights_acknowledgement','items'}
            or selection['schema']!=SELECTION):
        raise ValueError('Expected explicit archive selection manifest')
    rights=q.attested(selection['rights_acknowledgement'])
    items=selection['items']
    if not isinstance(items,list) or not 1<=len(items)<=MAX_ITEMS:
        raise ValueError('Bound private reference batch to 1–32 recordings')
    result=[]
    seen_ids=set()
    seen_audio=set()
    for row in items:
        if not isinstance(row,dict) or set(row)!={'id','wav','transcription','source_audio','source_audio_sha256',
                                               'source_group_sha256','conversion_evidence_sha256'}:
            raise ValueError('Invalid selected archive record')
        ident=row['id']
        if not isinstance(ident,str) or not IDENT.fullmatch(ident) or ident in seen_ids:
            raise ValueError('Invalid or repeated archive sample ID')
        seen_ids.add(ident)
        for key in ('source_audio_sha256','source_group_sha256','conversion_evidence_sha256'):
            q.sha(row[key])
        source_audio(root,row)
        info,_=wav(root,row['wav'])
        if info['pcm_sha256'] in seen_audio:
            raise ValueError('Repeated decoded PCM in reference selection')
        seen_audio.add(info['pcm_sha256'])
        transcription=row['transcription']
        if transcription is not None:
            path=relative(root,transcription)
            if path.suffix.lower()!='.txt':
                raise ValueError('Supply an archive plain-text transcription or null')
            transcript_sha=digest(read(path,MAX_TRANSCRIPT))
        else:
            transcript_sha=None
        # The archive supplies a passage transcription, not verified word
        # clocks. Never align by whitespace count or ASR prediction here.
        item={**row,**info,'transcription_sha256':transcript_sha,
              'status':'annotation-required' if info['rate']>=24000 else 'unsupported-native-rate'}
        if not passage:
            item.update(target_family='goat',target_word='go',reference_label=None,native_word_bounds=None)
        result.append(item)
    return {'schema':PASSAGE_PREPARED if passage else PREPARED,'source':SOURCE,'license_reference':LICENSE,
            'selection_sha256':q.digest(selection),'rights_acknowledgement_sha256':q.digest(rights),
            'items':result,'covered_families':list(qual.PASSAGE_FAMILIES) if passage else ['goat'],
            'uncovered_families':[] if passage else ['foot-strut','bath-trap','face','non-prevocalic-r'],
            'source_conversion_verified':False,'independent_annotation_verified':False,
            'training_authorized':False}


def task_index(prepared):
    """Fixed word tasks, not inferred annotation coverage."""
    if (not isinstance(prepared,dict) or prepared.get('schema') not in (PREPARED,PASSAGE_PREPARED)
            or prepared.get('training_authorized') is not False
            or prepared.get('source')!=SOURCE or prepared.get('license_reference')!=LICENSE):
        raise ValueError('Expected prepared reference inventory')
    items=prepared['items']
    if not isinstance(items,list) or not 1<=len(items)<=MAX_ITEMS:
        raise ValueError('Invalid prepared inventory size')
    if len({row['id'] for row in items})!=len(items):
        raise ValueError('Duplicate prepared sample ID')
    passage=prepared['schema']==PASSAGE_PREPARED
    families=list(qual.PASSAGE_FAMILIES) if passage else ['goat']
    if prepared.get('covered_families')!=families:
        raise ValueError('Prepared benchmark family list differs')
    return passage,{(row['id'],family):row for row in items for family in families}


def template(prepared,protocol_pin,*,evidence_class):
    q.sha(protocol_pin)
    passage,indexed=task_index(prepared)
    if evidence_class not in ('synthetic','independently-annotated-reported'):
        raise ValueError('Explicit reference evidence class required')
    return {'schema':PASSAGE_ANNOTATIONS if passage else ANNOTATIONS,'prepared_sha256':q.digest(prepared),
            'annotation_protocol_sha256':protocol_pin,'evidence_class':evidence_class,
            'items':[{'id':ident,'wav_sha256':row['wav_sha256'],
                      **({'family':family} if passage else {}),
                      'annotation_sha256':None,'status':'pending',
                      'reference':None,'start':None,'end':None}
                     for (ident,family),row in indexed.items()]}


def annotations(prepared,doc):
    passage,indexed=task_index(prepared)
    if (not isinstance(doc,dict) or set(doc)!={'schema','prepared_sha256','annotation_protocol_sha256','evidence_class','items'}
            or doc['schema']!=(PASSAGE_ANNOTATIONS if passage else ANNOTATIONS) or doc['prepared_sha256']!=q.digest(prepared)
            or doc['evidence_class'] not in ('synthetic','independently-annotated-reported')):
        raise ValueError('Annotation manifest must bind the frozen prepared inventory')
    q.sha(doc['annotation_protocol_sha256'])
    if not isinstance(doc['items'],list) or len(doc['items'])!=len(indexed):
        raise ValueError('Every prepared item needs a reference or explicit exclusion for every task')
    seen=set()
    ready=[]
    exclusions=Counter()
    bounds={}
    base={'id','wav_sha256','annotation_sha256','status'}|({'family'} if passage else set())
    for row in doc['items']:
        if not isinstance(row,dict):
            raise ValueError('Invalid annotation row')
        key=(row.get('id'),row.get('family') if passage else 'goat')
        if key not in indexed or key in seen:
            raise ValueError('Unknown or duplicate annotation task')
        seen.add(key)
        item=indexed[key]
        if row.get('wav_sha256')!=item['wav_sha256']:
            raise ValueError('Annotation belongs to a different decoded WAV')
        q.sha(row['annotation_sha256'])
        if row.get('status')=='excluded':
            if set(row)!=base|{'reason'} or row['reason'] not in (
                    'unsupported-native-rate','word-absent','unusable-audio','annotation-unavailable'):
                raise ValueError('Require explicit bounded exclusion reason')
            exclusions[(key[1]+':'+row['reason']) if passage else row['reason']]+=1
            continue
        if (set(row)!=base|{'reference','start','end'}
                or row['status']!='annotated' or row['reference'] not in qual.REFERENCES
                or item['status']!='annotation-required'
                or type(row['start']) is not int or type(row['end']) is not int
                or not 0<=row['start']<row['end']<=item['frames']
                or row['end']-row['start']>3*item['rate']):
            raise ValueError('Invalid independent native word annotation')
        if any(row['start']<b and a<row['end'] for a,b in bounds.get(key[0],[])):
            raise ValueError('Overlapping independent word annotations in one recording')
        bounds.setdefault(key[0],[]).append((row['start'],row['end']))
        ready.append((item,row))
    return ready,dict(exclusions)


def recheck(root,item):
    source_audio(root,item)
    info,pcm=wav(root,item['wav'])
    if any(info[key]!=item[key] for key in info):
        raise ValueError('Prepared reference audio changed')
    if item['transcription'] is not None:
        if digest(read(relative(root,item['transcription']),MAX_TRANSCRIPT))!=item['transcription_sha256']:
            raise ValueError('Prepared archive transcription changed')
    return pcm


def block_for(item,row,pcm):
    # Preserve local decoded sample clock, with two seconds of context.
    # A word never defines the model's ASR or phone request bounds.
    rate,channels=item['rate'],item['channels']
    start=max(0,row['start']-2*rate)
    end=min(item['frames'],row['end']+2*rate)
    width=channels*2
    session=q.digest({'wav_sha256':item['wav_sha256'],'start':start,'end':end})
    return Block(session,rate,channels,start,start,end,pcm[start*width:end*width])


def run(root,prepared,doc,*,fingerprint,labels,blank,observe_block):
    """Assemble the existing qualification schema using independent labels."""
    root=local(root,True)
    ready,excluded=annotations(prepared,doc)
    if not ready:
        raise ValueError('No independently annotated target occurrences')
    q.sha(fingerprint)
    passage=prepared['schema']==PASSAGE_PREPARED
    capability=qual.audit(labels,blank,fingerprint,benchmark=qual.PASSAGE_BENCHMARK if passage else None)
    # Validate every input before executing any analysis.
    for item in prepared['items']:
        recheck(root,item)
    cases=[]
    observed=Counter()
    for item,row in ready:
        block=block_for(item,row,recheck(root,item))
        observation=observe_block(block)
        expected={'session':block.session,'native_pcm_sha256':block.pcm_sha256,
                  'rate':block.rate,'channels':block.channels,'start':block.start,'end':block.end,
                  'core_start':block.core_start,'core_end':block.core_end,'training_eligible':False}
        if not isinstance(observation,dict) or any(observation.get(k)!=v for k,v in expected.items()):
            raise ValueError('Reference analysis does not bind the decoded native window')
        family=row['family'] if passage else 'goat'
        observed[family]+=1
        cases.append({'family':family,'reference':row['reference'],
                      'source_group_sha256':item['source_group_sha256'],
                      'annotation_sha256':row['annotation_sha256'],'start':row['start'],'end':row['end'],
                      'observation':observation,'observation_sha256':q.digest(observation)})
        recheck(root,item)
    result={'schema':qual.PASSAGE_CASES if passage else qual.CASES,'evidence_class':doc['evidence_class'],
            'annotation_protocol_sha256':doc['annotation_protocol_sha256'],
            'model_fingerprint':fingerprint,'vocabulary_sha256':capability['vocabulary_sha256'],
            'cases':cases}
    # Validate downstream compatibility before returning the private cases.
    evaluation=qual.evaluate(result,labels,blank,fingerprint)
    summary={'prepared_items':len(prepared['items']),'annotated_cases':len(cases),
             'exclusions':excluded,'prepared_sha256':q.digest(prepared),
             'annotations_sha256':q.digest(doc),'cases_sha256':q.digest(result),
             'evaluation':evaluation,'training_authorized':False}
    if passage:
        summary['task_counts']={family:{'scheduled':len(prepared['items']),
            'annotated':observed[family],
            'excluded':len(prepared['items'])-observed[family]} for family in qual.PASSAGE_FAMILIES}
    return result,summary


def analyse_local(root,prepared,doc,config,*,config_pin,scratch):
    from . import synthesis_analysis_queue as aq
    from .synthesis_acoustics import observe
    from .synthesis_shared import PinnedASR
    from .synthesis_diarization import SherpaDiarizer
    from .synthesis_phones import PhoneProvider
    root=local(root,True)
    scratch=local(scratch,True)
    if scratch.is_relative_to(root) or root.is_relative_to(scratch):
        raise ValueError('Keep writable analysis scratch separate from archive inputs')
    if (not isinstance(config,dict) or set(config)!={'schema','device','analysis'}
            or config['schema']!=CONFIG or config['device'] not in ('cpu','cuda')
            or q.digest(config)!=q.sha(config_pin)):
        raise ValueError('Require explicitly pinned local reference analysis settings')
    aq.settings(config['analysis'],local,[scratch,root])
    ready,_=annotations(prepared,doc)
    if not ready:
        raise ValueError('No independently annotated target occurrences')
    for item in prepared['items']:
        recheck(root,item)
    aq.verify_runtime(config)
    a=config['analysis']
    asr=PinnedASR(**a['asr'],device=config['device'])
    diarizer=SherpaDiarizer(**a['diarizer'])
    phone=PhoneProvider(**a['phones'],device=config['device'])
    # Same ASR-driven word windows and pinned lexicon as collection.
    # Independent labels and bounds are not supplied to these providers.
    def observe_block(block):
        aq.verify_runtime(config)
        result=observe(block,scratch_root=scratch,asr=asr,diarizer=diarizer,
                       phones=phone,lexicon=a['lexicon'])
        aq.verify_runtime(config)
        return result
    cases,summary=run(root,prepared,doc,fingerprint=phone.fingerprint,labels=phone.labels,
                      blank=phone.blank,observe_block=observe_block)
    summary['analysis_config_sha256']=config_pin
    return cases,summary


def write_new(path,value):
    path=Path(path)
    if (not path.is_absolute() or path.resolve()!=path or path.exists()
            or path.is_symlink() or not path.parent.is_dir()):
        raise ValueError('Require new canonical private output file')
    raw=(json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()
    if len(raw)>qual.MAX_BYTES:
        raise ValueError('Reference output exceeds downstream byte budget')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def main():
    parser=argparse.ArgumentParser(description='Private local Speech Accent Archive pronunciation qualification adapter')
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('prepare')
    p.add_argument('--selection',type=Path,required=True)
    p.add_argument('--benchmark',choices=(qual.PASSAGE_BENCHMARK,'goat-v1'),default=qual.PASSAGE_BENCHMARK)
    p=sub.add_parser('template')
    p.add_argument('--prepared',type=Path,required=True)
    p.add_argument('--annotation-protocol-sha256',required=True)
    p.add_argument('--evidence-class',choices=('synthetic','independently-annotated-reported'),required=True)
    for command in ('annotate','finalise'):
        p=sub.add_parser(command)
        p.add_argument('--prepared',type=Path,required=True)
        p.add_argument('--annotation-protocol-sha256',required=True)
        p.add_argument('--evidence-class',choices=('synthetic','independently-annotated-reported'),required=True)
        if command=='finalise':
            p.add_argument('--review',type=Path,required=True)
        else:
            p.add_argument('--navigation-hints',type=Path)
            p.add_argument('--navigation-hints-sha256')
            p.add_argument('--measure-effort',action='store_true')
    for command in ('agreement','adjudicate'):
        p=sub.add_parser(command)
        for key in ('prepared','left-review','right-review'):
            p.add_argument('--'+key,type=Path,required=True)
        if command=='agreement':
            p.add_argument('--annotation-protocol-sha256',required=True)
            p.add_argument('--evidence-class',choices=('synthetic','independently-annotated-reported'),required=True)
            for key in ('left-reviewer-sha256','right-reviewer-sha256','independence-evidence-sha256'):
                p.add_argument('--'+key,required=True)
        else:
            p.add_argument('--agreement-report',type=Path,required=True)
            p.add_argument('--agreement-report-sha256',required=True)
            p.add_argument('--adjudication-review',type=Path)
            p.add_argument('--adjudicator-sha256')
            p.add_argument('--adjudication-evidence-sha256')
    p=sub.add_parser('analyse')
    for key in ('prepared','annotations','analysis-config','scratch'):
        p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--analysis-config-sha256',required=True)
    for p in sub.choices.values():
        p.add_argument('--root',type=Path,required=True)
        p.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    root=local(args.root,True)
    if args.output.resolve().is_relative_to(root):
        raise ValueError('Keep private benchmark output separate from archive inputs')
    if args.output.exists() or not args.output.is_absolute() or args.output.resolve()!=args.output or not args.output.parent.is_dir():
        raise ValueError('Require new canonical private output')
    if args.command=='prepare':
        result=prepare(root,qual.local_json(args.selection),benchmark=args.benchmark)
        write_new(args.output,result)
        print(json.dumps({'prepared_items':len(result['items']),'prepared_sha256':q.digest(result)}))
    elif args.command=='template':
        result=template(qual.local_json(args.prepared),args.annotation_protocol_sha256,
                        evidence_class=args.evidence_class)
        write_new(args.output,result)
        print(json.dumps({'annotation_items':len(result['items']),'pending':True}))
    elif args.command in ('annotate','finalise'):
        from . import synthesis_saa_annotator as annotator
        prepared=qual.local_json(args.prepared)
        if args.command=='annotate':
            hints=None
            if args.navigation_hints is not None:
                hints=qual.local_json(args.navigation_hints)
                if q.digest(hints)!=q.sha(args.navigation_hints_sha256):
                    raise ValueError('Navigation hint digest differs')
            elif args.navigation_hints_sha256 is not None:
                raise ValueError('Supply the pinned navigation hint file')
            annotator.write_page(root,prepared,args.annotation_protocol_sha256,args.evidence_class,args.output,hints=hints,measure_effort=args.measure_effort)
            print(json.dumps({'annotation_tasks':len(task_index(prepared)[1]),
                              'private_workbench_created':True}))
        else:
            result=annotator.write_annotations(root,prepared,annotator.read_review(args.review),
                      args.annotation_protocol_sha256,args.evidence_class,args.output)
            print(json.dumps({'annotation_items':len(result['items']),
                              'annotations_sha256':q.digest(result)}))
    elif args.command in ('agreement','adjudicate'):
        from . import synthesis_saa_agreement as paired
        from . import synthesis_saa_annotator as annotator
        prepared=qual.local_json(args.prepared)
        task_index(prepared)
        left=annotator.read_review(args.left_review)
        right=annotator.read_review(args.right_review)
        for item in prepared['items']:
            recheck(root,item)
        if args.command=='agreement':
            result=paired.compare(prepared,left,right,
                protocol_pin=args.annotation_protocol_sha256,evidence_class=args.evidence_class,
                left_reviewer=args.left_reviewer_sha256,right_reviewer=args.right_reviewer_sha256,
                independence_evidence=args.independence_evidence_sha256)
            write_new(args.output,result)
            print(json.dumps({'agreement_report_sha256':q.digest(result),
                              'metrics':result['metrics'],
                              'adjudication_required':result['adjudication_required']}))
        else:
            result=paired.resolve(prepared,left,right,qual.local_json(args.agreement_report),
                report_pin=args.agreement_report_sha256,
                adjudication=annotator.read_review(args.adjudication_review) if args.adjudication_review else None,
                adjudicator=args.adjudicator_sha256,adjudication_evidence=args.adjudication_evidence_sha256)
            write_new(args.output,result)
            print(json.dumps({'annotation_items':len(result['items']),
                              'annotations_sha256':q.digest(result)}))
    else:
        cases,summary=analyse_local(root,qual.local_json(args.prepared),qual.local_json(args.annotations),
                                     qual.local_json(args.analysis_config),config_pin=args.analysis_config_sha256,
                                     scratch=args.scratch)
        write_new(args.output,cases)
        print(json.dumps(summary,sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
