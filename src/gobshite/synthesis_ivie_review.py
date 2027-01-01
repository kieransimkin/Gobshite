"""Prepare an independent word-timing handoff from pinned IViE search receipts.

The separate reviewer directory contains audio and optional untimed transcript,
not prominence tiers or model predictions. Independence is still attested.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from . import synthesis_ivie_search as search
from . import synthesis_ivie_preflight as pre
from . import synthesis_prominence_benchmark as bench

PACKET='gobshite.ivie-timing-review-packet.v1'
BINDING='gobshite.ivie-timing-review-binding.v1'
MAX_JSON=2*1024**2


def sha(data):
    return hashlib.sha256(data).hexdigest()


def directory(value):
    path=Path(value)
    if not path.is_absolute() or path.resolve()!=path or not path.is_dir():
        raise ValueError('Require canonical private local directory')
    return path


def read_pinned(root,name,prefix):
    match=re.fullmatch(prefix+r'-([0-9a-f]{64})\.json',name)
    if not match:
        raise ValueError('Require content-addressed JSON basename')
    raw=pre.read(root,name,MAX_JSON)
    if raw is None or sha(raw)!=match[1]:
        raise ValueError('Missing or changed pinned JSON')
    return json.loads(raw)


def write_pinned(root,prefix,obj):
    raw=json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False).encode('utf-8')
    if len(raw)>MAX_JSON:
        raise ValueError('Review metadata exceeds size limit')
    name=prefix+'-'+sha(raw)+'.json'
    search.store(root/name,raw)
    return name


def verified(root,row,ext,url,limit):
    spec=row['assets'][ext]
    name=row['recording_id']+'.'+ext
    if spec['path']!=name or spec['url']!=url:
        raise ValueError('Acquired asset binding differs')
    data=pre.read(root,name,limit)
    if data is None or len(data)!=spec['bytes'] or sha(data)!=bench.pin(spec['sha256']):
        raise ValueError('Acquired asset missing or changed')
    return data


def prepare(root,receipt_name,review_root):
    root,review_root=directory(root),directory(review_root)
    if root.is_relative_to(review_root) or review_root.is_relative_to(root):
        raise ValueError('Reviewer directory must be separate from source directory')
    for path in review_root.iterdir():
        if (path.is_symlink() or path.is_junction() or not path.is_file()
                or not re.fullmatch(r'(?:[0-9a-f]{64}\.(?:wav|transcript)|timing-packet-[0-9a-f]{64}\.json|IVIE-TERMS\.txt)',path.name)):
            raise ValueError('Use a dedicated reviewer directory without other artifacts')
    receipt=read_pinned(root,receipt_name,'acquisition')
    if (receipt['schema']!=search.SCHEMA or receipt['training_authorized'] is not False
            or receipt['catalogue_url']!=search.SEARCH):
        raise ValueError('Unexpected acquisition receipt')
    bench.attested(receipt['rights_evidence'])
    snapshot=bench.pin(receipt['catalogue_sha256'])
    raw=pre.read(root,'catalogue-'+snapshot+'.html',search.cat.MAX_HTML)
    if raw is None or sha(raw)!=snapshot:
        raise ValueError('Frozen catalogue missing or changed')
    catalogue={r['recording_id']:r for r in search.discover(raw)}
    if receipt['catalogue_recordings']!=len(catalogue):
        raise ValueError('Catalogue denominator differs')
    rows=receipt['records']
    if not isinstance(rows,list) or not 1<=len(rows)<=32:
        raise ValueError('Bound acquisition receipt inventory')
    seen=set()
    tasks=[]
    bindings=[]
    total=0
    for row in rows:
        ident=row['recording_id']
        expected=catalogue.get(ident)
        if (ident in seen or expected is None or row['training_authorized'] is not False
                or any(row.get(k)!=v for k,v in expected.items() if k!='assets')):
            raise ValueError('Recording metadata differs from catalogue')
        seen.add(ident)
        bound={k:v for k,v in expected.items() if k!='assets'}
        if row['status']=='incomplete':
            bindings.append({**bound,'status':'incomplete-acquisition'})
            continue
        if (row['status']!='needs-independent-timed-orthography'
                or not {'wav','pms'}<=set(row['assets'])
                or set(row['assets'])!=set(expected['assets'])):
            raise ValueError('Unexpected completed acquisition inventory')
        wav=verified(root,row,'wav',expected['assets']['wav'],min(search.MAX_AUDIO,search.MAX_TOTAL-total))
        total+=len(wav)
        clock=search.validate('wav',wav)
        if any(row['assets']['wav'].get(k)!=v for k,v in clock.items()):
            raise ValueError('Acquired WAV clock differs')
        pms=verified(root,row,'pms',expected['assets']['pms'],min(search.MAX_LABEL,search.MAX_TOTAL-total))
        total+=len(pms)
        if clock['frames']<3*clock['rate']:
            bindings.append({**bound,'clock':clock,'status':'too-short-for-benchmark'})
            continue
        # The reviewer sees neither the prominence points nor the binding.
        ident_pin=bench.digest([snapshot,ident,row['assets']['wav']['sha256']])
        wav_name=ident_pin+'.wav'
        search.store(review_root/wav_name,wav)
        task=dict(task_id=ident_pin,audio=wav_name,audio_sha256=sha(wav),**clock)
        if 'transcript' in row['assets']:
            transcript=verified(root,row,'transcript',expected['assets']['transcript'],
                                min(search.MAX_LABEL,search.MAX_TOTAL-total))
            total+=len(transcript)
            name=ident_pin+'.transcript'
            search.store(review_root/name,transcript)
            task.update(transcript=name,transcript_sha256=sha(transcript))
        tasks.append(task)
        bindings.append({**bound,'task_id':ident_pin,'clock':clock,'status':'awaiting-review',
                         'wav':row['assets']['wav'],'prominence':row['assets']['pms']})
    search.store(review_root/'IVIE-TERMS.txt',search.NOTICE.encode('utf-8'))
    packet=dict(schema=PACKET,tasks=tasks,training_authorized=False,
        instructions='Review native word onsets and ends without consulting prominence tiers or model predictions. '
                     'Choose non-overlapping 3–25 second clips before seeing reference labels; record uncertain words '
                     'and any unusable recordings explicitly. Untimed transcript is a guide, not alignment evidence.')
    packet_name=write_pinned(review_root,'timing-packet',packet)
    binding=dict(schema=BINDING,acquisition_receipt=receipt_name,catalogue_sha256=snapshot,
                 packet_sha256=bench.digest(packet),rights_evidence=receipt['rights_evidence'],
                 recordings=bindings,training_authorized=False)
    binding_name=write_pinned(root,'timing-binding',binding)
    return dict(packet=packet_name,binding=binding_name,tasks=len(tasks),
                status_counts=dict(Counter(r['status'] for r in bindings)),training_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('receipt')
    parser.add_argument('review_directory')
    args=parser.parse_args()
    print(json.dumps(prepare(args.root,args.receipt,args.review_directory),indent=2,sort_keys=True))


if __name__=='__main__':
    main()
