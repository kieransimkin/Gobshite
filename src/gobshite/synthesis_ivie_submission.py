"""Validate independent timing submissions without exposing prominence labels."""
import argparse
import json

from . import synthesis_ivie_review as review
from . import synthesis_prominence_benchmark as bench
from . import synthesis_ivie_search as search
from . import synthesis_ivie_preflight as pre

SCHEMA='gobshite.ivie-timing-submission.v1'


def validate(packet, submission):
    if (packet['schema']!=review.PACKET or packet['training_authorized'] is not False
            or submission['schema']!=SCHEMA or submission['training_authorized'] is not False
            or submission['packet_sha256']!=bench.digest(packet)):
        raise ValueError('Submission packet binding differs')
    bench.attested(submission['independence_evidence'])
    tasks=packet['tasks']
    if not isinstance(tasks,list) or len(tasks)>32:
        raise ValueError('Invalid task inventory')
    known={bench.pin(t['task_id']):t for t in tasks}
    rows=submission['tasks']
    if not isinstance(rows,list) or len(rows)!=len(tasks) or len(known)!=len(tasks):
        raise ValueError('Account for every task')
    seen=set()
    for row in rows:
        ident=row['task_id']
        if ident not in known or ident in seen:
            raise ValueError('Unknown or duplicate task')
        seen.add(ident)
        task=known[ident]
        if row['audio_sha256']!=task['audio_sha256']:
            raise ValueError('Audio binding differs')
        clips=row['clips']
        if not isinstance(clips,list) or len(clips)>128:
            raise ValueError('Bound clip inventory')
        if row['status']=='unusable':
            if clips:
                raise ValueError('Unusable task contains clips')
            bench.attested(row['reason'])
            continue
        if row['status']!='reviewed' or not clips:
            raise ValueError('Require reviewed clips or explicit exclusion')
        cursor=0
        for clip in clips:
            a,b=clip['start'],clip['end']
            if (type(a) is not int or type(b) is not int
                    or not cursor<=a<b<=task['frames']
                    or not 3*task['rate']<=b-a<=25*task['rate']):
                raise ValueError('Invalid native clip clock')
            cursor=b
            spans=clip['spans']
            if not isinstance(spans,list) or not 1<=len(spans)<=300:
                raise ValueError('Bound reviewed span inventory')
            pos=a
            for span in spans:
                x,y=span['start'],span['end']
                if (set(span)!={'start','end','kind'} or type(x) is not int
                        or type(y) is not int or not pos<=x<y<=b
                        or span['kind'] not in ('word','uncertain','nonword')):
                    raise ValueError('Invalid independent span')
                pos=y
            if not any(s['kind']=='word' for s in spans):
                raise ValueError('Require at least one reviewed word')
    return rows


def accept(root,packet_name,submission):
    root=review.directory(root)
    packet=review.read_pinned(root,packet_name,'timing-packet')
    rows=validate(packet,submission)
    total=0
    for task in packet['tasks']:
        name=bench.pin(task['task_id'])+'.wav'
        if task['audio']!=name:
            raise ValueError('Invalid task audio path')
        data=pre.read(root,name,min(search.MAX_AUDIO,search.MAX_TOTAL-total))
        if data is None or review.sha(data)!=bench.pin(task['audio_sha256']):
            raise ValueError('Task audio missing or changed')
        total+=len(data)
        if any(task[k]!=v for k,v in search.validate('wav',data).items()):
            raise ValueError('Task audio clock differs')
    name=review.write_pinned(root,'timing-submission',submission)
    return dict(submission=name,tasks=len(rows),
                clips=sum(len(r['clips']) for r in rows),
                excluded=sum(r['status']=='unusable' for r in rows),
                training_authorized=False,qualification_passed=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('review_directory')
    parser.add_argument('packet')
    parser.add_argument('submission')
    args=parser.parse_args()
    print(json.dumps(accept(args.review_directory,args.packet,bench.load(args.submission)),
                     indent=2,sort_keys=True))


if __name__=='__main__':
    main()
