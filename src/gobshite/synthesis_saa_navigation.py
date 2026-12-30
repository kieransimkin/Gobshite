"""Optional coarse orthographic ASR navigation for private reference review.

Never supplies phone predictions, confidence scores, exact word selections
or labels to a reviewer. Assisted boundaries are not fully model-blind.
"""
import argparse
from collections import Counter
from importlib.metadata import version
import math
import json
from pathlib import Path

from . import synthesis_saa_reference as saa
from . import synthesis_saa_annotator as ui
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual
from .synthesis_audio import Block, analyse_block
from .synthesis_shared import normalize_word, snapshot

SCHEMA='gobshite.saa-navigation-hints.v1'
POLICY='coarse-orthographic-20s-core-v1'
CORE=20
CONTEXT=2
RUNTIMES=('danceflow-stemlab','faster-whisper','ctranslate2')


def windows(item,pcm):
    rate=item['rate']
    width=2*item['channels']
    if len(pcm)!=item['frames']*width:
        raise ValueError('Native PCM differs from inventory')
    for core in range(0,item['frames'],CORE*rate):
        end=min(core+CORE*rate,item['frames'])
        first=max(0,core-CONTEXT*rate)
        last=min(item['frames'],end+CONTEXT*rate)
        yield Block(item['wav_sha256'],rate,item['channels'],first,core,end,
                    pcm[first*width:last*width])


def safe_hits(block,report,words,fingerprint):
    expected={'schema':'gobshite.synthesis-asr-evidence.v1',
              'session':block.session,'native_pcm_sha256':block.pcm_sha256,
              'native_rate':block.rate,'native_channels':block.channels,
              'native_start':block.start,'native_end':block.end,
              'core_start':block.core_start,'core_end':block.core_end,
              'model_fingerprint':fingerprint,'training_eligible':False}
    if not isinstance(report,dict) or any(report.get(k)!=v for k,v in expected.items()):
        raise ValueError('Navigation observation differs from pinned native window')
    q.sha(report['analysis_wav_sha256'])
    if report.get('flags')!=[]:
        return None
    rows=report.get('words')
    if not isinstance(rows,list) or len(rows)>300:
        raise ValueError('Unbounded navigation word evidence')
    result=[]
    cursor=block.start
    for row in rows:
        a,b=row['start'],row['end']
        if type(a) is not int or type(b) is not int or not cursor<=a<b<=block.end:
            return None
        cursor=b
        text=row.get('text')
        confidence=row.get('confidence')
        if not isinstance(text,str) or len(text)>128:
            raise ValueError('Invalid word hypothesis')
        word=normalize_word(text)
        if word not in words:
            continue
        # Retain ambiguous occurrences as a veto, not a best-score choice.
        if not block.core_start<=a<block.core_end:
            continue
        valid=(b<=block.core_end and row.get('inside_core') is True and row.get('touches_block_edge') is False
               and type(confidence) in (int,float) and math.isfinite(confidence)
               and .8<=confidence<=1 and b-a<=3*block.rate)
        result.append((word,(a,b) if valid else None))
    return result


def coarse(bounds,rate,frames):
    a,b=bounds
    # Whole-second boundaries with one second extra either side, never the
    # ASR word interval itself. This is a viewport, not a selected word.
    return [max(0,(a//rate-1)*rate),min(frames,((b+rate-1)//rate+1)*rate)]


def build(root,prepared,protocol_pin,evidence_class,*,model_fingerprint,settings_pin,observe):
    q.sha(model_fingerprint);q.sha(settings_pin)
    root=saa.local(root,True)
    data=ui.metadata(prepared,protocol_pin,evidence_class)
    for item in prepared['items']:
        saa.recheck(root,item)
    tasks={}
    for t in data['tasks']:
        tasks.setdefault(t['id'],[]).append(t)
    hints=[]
    for item in prepared['items']:
        targets=tasks[item['id']]
        hits={t['word']:[] for t in targets}
        incomplete=False
        if item['status']=='annotation-required':
            pcm=saa.recheck(root,item)
            for block in windows(item,pcm):
                report=observe(block)
                found=safe_hits(block,report,hits,model_fingerprint)
                if found is None:
                    incomplete=True
                else:
                    for word,bounds in found:
                        hits[word].append(bounds)
            saa.recheck(root,item)
        for t in targets:
            found=hits[t['word']]
            status=('unsupported-native-rate' if item['status']!='annotation-required' else
                    'incomplete-asr' if incomplete else
                    'no-match' if not found else
                    'ambiguous-or-unsafe' if len(found)!=1 or found[0] is None else 'available')
            hints.append({'id':t['id'],'family':t['family'],'wav_sha256':t['wav_sha256'],
                          'status':status,'viewport':coarse(found[0],item['rate'],item['frames'])
                          if status=='available' else None})
    return {'schema':SCHEMA,'policy':POLICY,'prepared_sha256':data['prepared_sha256'],
            'annotation_protocol_sha256':protocol_pin,'evidence_class':evidence_class,
            'model_fingerprint':model_fingerprint,'settings_sha256':settings_pin,
            'fully_model_blind_boundaries':False,'training_authorized':False,'tasks':hints}


def validate(prepared,doc,protocol_pin,evidence_class):
    data=ui.metadata(prepared,protocol_pin,evidence_class)
    expected={'schema':SCHEMA,'policy':POLICY,'prepared_sha256':data['prepared_sha256'],
              'annotation_protocol_sha256':protocol_pin,'evidence_class':evidence_class,
              'fully_model_blind_boundaries':False,'training_authorized':False}
    if (not isinstance(doc,dict) or set(doc)!=set(expected)|{'model_fingerprint','settings_sha256','tasks'}
            or any(doc.get(k)!=v for k,v in expected.items())):
        raise ValueError('Navigation hints differ from frozen inventory/protocol')
    q.sha(doc['model_fingerprint']);q.sha(doc['settings_sha256'])
    indexed={(t['id'],t['family']):t for t in data['tasks']}
    rows=doc['tasks']
    if not isinstance(rows,list) or len(rows)!=len(indexed):
        raise ValueError('Incomplete navigation inventory')
    result={}
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'id','family','wav_sha256','status','viewport'}:
            raise ValueError('Invalid navigation fields')
        key=(row['id'],row['family'])
        if key not in indexed or key in result:
            raise ValueError('Unknown or duplicate navigation task')
        t=indexed[key]
        if row['wav_sha256']!=t['wav_sha256']:
            raise ValueError('Navigation belongs to a different WAV')
        status,viewport=row['status'],row['viewport']
        if status=='available':
            if (t['status']!='annotation-required' or not isinstance(viewport,list) or len(viewport)!=2
                    or any(type(v) is not int for v in viewport)
                    or not 0<=viewport[0]<viewport[1]<=t['frames']
                    or viewport[0]%t['rate'] or (viewport[1]!=t['frames'] and viewport[1]%t['rate'])
                    or viewport[1]-viewport[0]>6*t['rate']):
                raise ValueError('Invalid coarse navigation viewport')
        elif status not in ('unsupported-native-rate','incomplete-asr','no-match','ambiguous-or-unsafe') or viewport is not None:
            raise ValueError('Invalid unavailable navigation status')
        result[key]=row
    return result


def local_build(root,prepared,protocol_pin,evidence_class,config,config_pin,scratch):
    root=saa.local(root,True)
    scratch=saa.local(scratch,True)
    if (not isinstance(config,dict) or set(config)!={'model','device','model_fingerprint','runtime_versions'}
            or config['device'] not in ('cpu','cuda') or q.digest(config)!=q.sha(config_pin)
            or not isinstance(config['runtime_versions'],dict) or set(config['runtime_versions'])!=set(RUNTIMES)):
        raise ValueError('Require exact pinned navigation settings')
    model=saa.local(config['model'],True)
    pin=q.sha(config['model_fingerprint'])
    for a,b in ((root,scratch),(model,scratch),(model,root)):
        if a.is_relative_to(b) or b.is_relative_to(a):
            raise ValueError('Keep archive, model and writable scratch separate')
    def verify():
        if any(version(k)!=v for k,v in config['runtime_versions'].items()) or snapshot(model)!=pin:
            raise ValueError('Navigation runtime or model differs from pin')
    verify()
    def observe(block):
        verify()
        report=analyse_block(block,model,config['device'],scratch_root=scratch)
        verify()
        return {**report,'model_fingerprint':pin}
    return build(root,prepared,protocol_pin,evidence_class,model_fingerprint=pin,
                 settings_pin=config_pin,observe=observe)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('root','prepared','config','scratch','output'):
        p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--config-sha256',required=True)
    p.add_argument('--annotation-protocol-sha256',required=True)
    p.add_argument('--evidence-class',choices=ui.EVIDENCE_CLASSES,required=True)
    args=p.parse_args()
    root=saa.local(args.root,True)
    output=args.output
    if (not output.is_absolute() or output.resolve()!=output or output.exists()
            or output.is_relative_to(root) or not output.parent.is_dir()):
        raise ValueError('Require new private hint output outside archive')
    doc=local_build(root,qual.local_json(args.prepared),args.annotation_protocol_sha256,
                    args.evidence_class,qual.local_json(args.config),args.config_sha256,args.scratch)
    saa.write_new(output,doc)
    print(json.dumps({'hints_sha256':q.digest(doc),'status_counts':dict(Counter(t['status'] for t in doc['tasks']))},sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
