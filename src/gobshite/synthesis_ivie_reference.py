"""Convert accepted blind IViE timing reviews to private benchmark references.

No inferred boundaries, publisher orthography fabrication, model inference or training.
"""
import argparse
from collections import Counter
import io
import json
import wave

from . import synthesis_ivie_import as ivie
from . import synthesis_ivie_review as review
from . import synthesis_ivie_search as search
from . import synthesis_ivie_preflight as pre
from . import synthesis_ivie_submission as submission
from . import synthesis_prominence_benchmark as bench


def reviewed_labels(marks, spans, start, end):
    if not marks:
        raise ValueError('Require nonempty publisher prominence tier')
    if any(tag in ('P', '#') and p in (start, end) for p, tag in marks):
        raise ValueError('Ambiguous prominence point on clip boundary')
    # The review supplies the endpoints: this is NOT a publisher orthographic tier.
    # Reuse the strict label mapping, without claiming orthographic corroboration.
    return ivie.labels([(s['end'], '') for s in spans], marks, spans, start, end)


def convert(root, binding_name, reviewer_root, packet_name, submission_name, config):
    root, reviewer_root = review.directory(root), review.directory(reviewer_root)
    if root.is_relative_to(reviewer_root) or reviewer_root.is_relative_to(root):
        raise ValueError('Require separate private source and reviewer directories')
    if set(config) != {'pipeline_sha256', 'excluded', 'annotation_evidence'}:
        raise ValueError('Require explicit pipeline, exclusions and annotation attestation')
    bench.pin(config['pipeline_sha256'])
    bench.attested(config['annotation_evidence'])
    packet = review.read_pinned(reviewer_root, packet_name, 'timing-packet')
    returned = review.read_pinned(reviewer_root, submission_name, 'timing-submission')
    rows = submission.validate(packet, returned)
    binding = review.read_pinned(root, binding_name, 'timing-binding')
    if (binding['schema'] != review.BINDING or binding['training_authorized'] is not False
            or binding['packet_sha256'] != bench.digest(packet)):
        raise ValueError('Private binding differs from review packet')
    receipt = review.read_pinned(root, binding['acquisition_receipt'], 'acquisition')
    snapshot = bench.pin(binding['catalogue_sha256'])
    if (receipt['schema'] != search.SCHEMA or receipt['training_authorized'] is not False
            or receipt['catalogue_url'] != search.SEARCH
            or receipt['catalogue_sha256'] != snapshot
            or receipt['rights_evidence'] != binding['rights_evidence']):
        raise ValueError('Acquisition provenance differs')
    bench.attested(receipt['rights_evidence'])
    raw = pre.read(root, 'catalogue-'+snapshot+'.html', search.cat.MAX_HTML)
    if raw is None or review.sha(raw) != snapshot:
        raise ValueError('Frozen catalogue missing or changed')
    catalogue = {r['recording_id']: r for r in search.discover(raw)}
    if receipt['catalogue_recordings'] != len(catalogue):
        raise ValueError('Catalogue denominator differs')
    originals = receipt['records']
    bindings = binding['recordings']
    if (not isinstance(originals, list) or not 1 <= len(originals) <= 32
            or not isinstance(bindings, list) or len(bindings) != len(originals)):
        raise ValueError('Bound complete recording inventory')
    tasks = {t['task_id']: t for t in packet['tasks']}
    returns = {r['task_id']: r for r in rows}
    seen, accounted = set(), set()
    wav_groups, intervals = {}, {}
    status = Counter()
    reference = dict(schema=bench.REFERENCE, label_task=ivie.TASK,
        held_out=True, training_authorized=False, cases=[],
        rights_evidence=receipt['rights_evidence'],
        independence_evidence=returned['independence_evidence'], **config)
    total = 0
    for row, bound in zip(originals, bindings):
        ident = row['recording_id']
        expected = catalogue.get(ident)
        if (ident in seen or expected is None or row['training_authorized'] is not False
                or any(row.get(k) != v for k,v in expected.items() if k != 'assets')):
            raise ValueError('Acquired recording metadata differs')
        seen.add(ident)
        metadata = {k:v for k,v in expected.items() if k != 'assets'}
        if row['status'] == 'incomplete':
            if bound != {**metadata, 'status':'incomplete-acquisition'}:
                raise ValueError('Incomplete recording binding differs')
            status['incomplete-acquisition'] += 1
            continue
        if (row['status'] != 'needs-independent-timed-orthography'
                or not {'wav','pms'} <= set(row['assets'])
                or set(row['assets']) != set(expected['assets'])):
            raise ValueError('Completed acquisition inventory differs')
        wav = review.verified(root,row,'wav',expected['assets']['wav'],
                              min(search.MAX_AUDIO,search.MAX_TOTAL-total))
        total += len(wav)
        clock = search.validate('wav',wav)
        if any(row['assets']['wav'].get(k) != v for k,v in clock.items()):
            raise ValueError('Original WAV clock differs')
        pms = review.verified(root,row,'pms',expected['assets']['pms'],
                              min(search.MAX_LABEL,search.MAX_TOTAL-total))
        total += len(pms)
        if clock['frames'] < 3*clock['rate']:
            if bound != {**metadata,'clock':clock,'status':'too-short-for-benchmark'}:
                raise ValueError('Short recording binding differs')
            status['too-short-for-benchmark'] += 1
            continue
        task_id = bench.digest([snapshot,ident,row['assets']['wav']['sha256']])
        if (bound != {**metadata,'task_id':task_id,'clock':clock,'status':'awaiting-review',
                     'wav':row['assets']['wav'],'prominence':row['assets']['pms']}
                or task_id not in tasks or task_id in accounted):
            raise ValueError('Review task source binding differs')
        accounted.add(task_id)
        task = tasks[task_id]
        if (task['audio'] != task_id+'.wav' or task['audio_sha256'] != review.sha(wav)
                or any(task.get(k) != v for k,v in clock.items())):
            raise ValueError('Reviewed audio binding differs')
        copy = pre.read(reviewer_root,task['audio'],search.MAX_AUDIO)
        if copy is None or review.sha(copy) != task['audio_sha256']:
            raise ValueError('Reviewer audio missing or changed')
        if 'transcript' in row['assets']:
            transcript = review.verified(root,row,'transcript',expected['assets']['transcript'],
                min(search.MAX_LABEL,search.MAX_TOTAL-total))
            total += len(transcript)
            if (task.get('transcript') != task_id+'.transcript'
                    or task.get('transcript_sha256') != review.sha(transcript)):
                raise ValueError('Untimed transcript binding differs')
            copied = pre.read(reviewer_root,task['transcript'],search.MAX_LABEL)
            if copied is None or review.sha(copied) != task['transcript_sha256']:
                raise ValueError('Reviewer transcript missing or changed')
        elif 'transcript' in task or 'transcript_sha256' in task:
            raise ValueError('Unexpected reviewer transcript')
        wav_pin = review.sha(wav)
        group = metadata['source_group_sha256']
        if wav_groups.setdefault(wav_pin,group) != group:
            raise ValueError('Same WAV assigned different source groups')
        returned_row = returns[task_id]
        if returned_row['status'] == 'unusable':
            status['unusable'] += 1
            continue
        marks = ivie.tier(pms,clock['rate'],clock['frames'])
        with wave.open(io.BytesIO(wav),'rb') as audio:
            for clip in returned_row['clips']:
                a,b = clip['start'],clip['end']
                prior = intervals.setdefault(wav_pin,[])
                if any(x < b and a < y for x,y in prior):
                    raise ValueError('Overlapping held-out source slices')
                prior.append((a,b))
                words = reviewed_labels(marks,clip['spans'],a,b)
                audio.setpos(a)
                pcm = audio.readframes(b-a)
                if len(pcm) != (b-a)*clock['channels']*2:
                    raise ValueError('Truncated native PCM')
                reference['cases'].append(dict(
                    pcm_sha256=review.sha(pcm),start=a,end=b,rate=clock['rate'],
                    channels=clock['channels'],words=words,
                    **{k:metadata[k] for k in ('region','style','source_group_sha256',
                        'speaker_group_sha256','participant_group_sha256s')},
                    ivie_asset_sha256={'wav':review.sha(wav),'prominence':review.sha(pms)},
                    timing_task_id=task_id))
        status['reviewed'] += 1
    if accounted != set(tasks):
        raise ValueError('Unaccounted review packet tasks')
    bench.reference_cases(reference)
    reference['ivie_review_conversion'] = dict(
        binding=binding_name,packet_sha256=bench.digest(packet),
        submission_sha256=bench.digest(returned),acquisition_receipt=binding['acquisition_receipt'],
        catalogue_sha256=snapshot,recordings=len(originals),status_counts=dict(status),
        orthographic_corroboration=False,qualification_passed=False)
    name = review.write_pinned(root,'prominence-reference',reference)
    return dict(reference=name,reference_sha256=bench.digest(reference),
                clips=len(reference['cases']),status_counts=dict(status),
                qualification_passed=False,training_authorized=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('binding')
    parser.add_argument('review_directory')
    parser.add_argument('packet')
    parser.add_argument('submission')
    parser.add_argument('config')
    args = parser.parse_args()
    print(json.dumps(convert(args.root,args.binding,args.review_directory,args.packet,
        args.submission,bench.load(args.config)),indent=2,sort_keys=True,allow_nan=False))


if __name__ == '__main__':
    main()
