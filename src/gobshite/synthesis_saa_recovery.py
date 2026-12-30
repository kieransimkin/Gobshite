"""Diagnose failed SAA acquisition and recover verified local recordings.

No network access or changes to the original acquisition. Recovery outputs
are separate candidate bundles, not additional ledger credit.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil

from . import synthesis_saa_batch as batch
from . import synthesis_saa_coverage_reconcile as reconcile
from . import synthesis_saa_osf as osf
from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

REPORT = 'gobshite.saa-recovery-diagnostics.v1'
RECOVERY = 'gobshite.saa-local-recovery.v1'
LOCAL = ('decoder-timeout','decoder-error','bundle-byte-budget','not-examined-batch-full')
NETWORK = ('network-error','download-deadline')
DUPLICATE = ('duplicate-original','duplicate-decoded-pcm','not-examined-group-already-selected')
INELIGIBLE = ('unsupported-native-rate','unsupported-channels','unsupported-container',
              'unsupported-decoded-duration-or-format','invalid-audio-stream')
INTEGRITY = ('receipt-mismatch','transcription-changed','stored-file-mismatch','size-mismatch','sha256-mismatch',
             'response-size-or-encoding-mismatch','unexpected-response','redirect-refused',
             'source-changed','decoder-evidence-mismatch','native-format-changed',
             'missing-or-invalid-input','unsupported-input-extension')


def classify(acquisition, preparation):
    if acquisition != 'acquired':
        if acquisition in NETWORK:
            return 'retry-pinned-download'
        if acquisition in INTEGRITY:
            return 'review-integrity'
        return 'review-acquisition'
    if preparation == 'selected':
        return 'already-prepared'
    if preparation in LOCAL:
        return 'reprocess-local'
    if preparation in DUPLICATE:
        return 'review-duplicate'
    if preparation in INELIGIBLE:
        return 'outside-native-policy'
    if preparation in INTEGRITY:
        return 'review-integrity'
    return 'review-preparation'


def diagnose(directory, resolved, *, acquisition_pin, resolved_pin):
    if q.digest(resolved) != q.sha(resolved_pin):
        raise ValueError('Resolved selection differs from pin')
    acquired, prepared_status, _, prepared = reconcile.acquisition_artifacts(
        directory, resolved, acquisition_pin=acquisition_pin)
    rows = osf.validate(resolved)
    local, retry, outcomes = [], [], []
    for row in rows:
        ident = row['id']
        a, p = acquired[ident], prepared_status.get(ident)
        action = classify(a,p)
        outcomes.append({'id':ident,'acquisition_status':a,
                         'preparation_status':p,'action':action})
        if action == 'reprocess-local':
            local.append({'id':ident,'source_group_sha256':row['source_group_sha256'],
                          'source_audio':ident+'/original.'+row['audio']['format'],
                          'transcription':ident+'/transcription.txt' if row['transcription'] else None})
        elif action == 'retry-pinned-download':
            retry.append(row)
    # Recover budget-deferred recordings first, then transient decoder failures.
    priority = {'not-examined-batch-full':0,'bundle-byte-budget':1,
                'decoder-timeout':2,'decoder-error':3}
    local.sort(key=lambda r:priority[prepared_status[r['id']]])
    local_doc = ({'schema':batch.SCHEMA,'rights_acknowledgement':resolved['rights_acknowledgement'],
                  'items':local} if local else None)
    retry_doc = ({**resolved,'items':retry} if retry else None)
    if local_doc:
        batch.validate(local_doc)
    if retry_doc:
        osf.validate(retry_doc)
    report = {'schema':REPORT,'resolved_selection_sha256':resolved_pin,
              'acquisition_report_sha256':acquisition_pin,
              'action_counts':dict(Counter(r['action'] for r in outcomes)),
              'candidate_count':len(rows),'local_candidate_count':len(local),
              'retry_candidate_count':len(retry),'private_outcomes':outcomes,
              'local_candidates_sha256':q.digest(local_doc) if local_doc else None,
              'retry_selection_sha256':q.digest(retry_doc) if retry_doc else None,
              'original_prepared_sha256':q.digest(prepared) if prepared else None,
              'requires_explicit_retry_authorization':True,'training_authorized':False}
    return report, local_doc, retry_doc, prepared


def destination(directory, output):
    directory = saa.local(directory, True)
    output = Path(output)
    if (not output.is_absolute() or output.resolve()!=output or output.exists()
            or output.is_symlink() or not output.parent.is_dir()
            or output.is_relative_to(directory) or directory.is_relative_to(output)):
        raise ValueError('Require new private output outside original acquisition')
    return output


def build_diagnostics(directory,resolved,output,*,acquisition_pin,resolved_pin):
    output = destination(directory,output)
    report, local, retry, _ = diagnose(directory,resolved,acquisition_pin=acquisition_pin,
                                       resolved_pin=resolved_pin)
    output.mkdir(mode=0o700)
    try:
        saa.write_new(output/'diagnostics.json',report)
        if local:
            saa.write_new(output/'local-candidates.json',local)
        if retry:
            saa.write_new(output/'retry-selection.json',retry)
    except BaseException:
        shutil.rmtree(output)
        raise
    return report


def annotation_inventory(root, selection, prepared, eligible):
    """Reprepare exactly the nonoverlapping subset, preserving its native evidence."""
    if not isinstance(eligible,list) or not eligible or len(set(eligible))!=len(eligible):
        raise ValueError('Require nonempty unique eligible recovery IDs')
    ids = set(eligible)
    if ids - {r['id'] for r in prepared['items']}:
        raise ValueError('Unknown eligible recovery ID')
    subset = {**selection,'items':[r for r in selection['items'] if r['id'] in ids]}
    inventory = saa.prepare(root,subset)
    expected = [r for r in prepared['items'] if r['id'] in ids]
    if inventory['items'] != expected or len(expected)!=len(ids):
        raise ValueError('Eligible recovery inventory differs from prepared source')
    return inventory


def recover(directory,resolved,diagnostics,output,*,acquisition_pin,resolved_pin,
            diagnostics_pin,limit=saa.MAX_ITEMS,prepare=batch.build):
    """Reprocess local candidates only, using the unchanged native decoder policy."""
    directory = saa.local(directory,True)
    output = destination(directory,output)
    report,local,_,previous = diagnose(directory,resolved,acquisition_pin=acquisition_pin,
                                       resolved_pin=resolved_pin)
    if diagnostics != report or q.digest(diagnostics)!=q.sha(diagnostics_pin):
        raise ValueError('Diagnostics differ from verified original acquisition')
    if local is None:
        raise ValueError('No eligible local recovery candidates')
    if type(limit) is not int or not 1<=limit<=saa.MAX_ITEMS:
        raise ValueError('Invalid recovery batch limit')
    specs = {r['id']:r for r in osf.validate(resolved)}
    prior = {k:{r[k] for r in previous['items']} if previous else set()
             for k in ('source_group_sha256','source_audio_sha256','pcm_sha256')}
    output.mkdir(mode=0o700)
    try:
        bundle = output/'reference-bundle'
        prep = prepare(directory/'downloads',local,bundle,limit=limit)
        # Read and verify the preparation result before publishing a receipt.
        if qual.local_json(bundle/'report.json') != prep or prep.get('schema')!=batch.REPORT:
            raise ValueError('Recovery preparation receipt differs')
        if prep['input_sha256'] != q.digest(local) or prep.get('training_authorized') is not False:
            raise ValueError('Recovery preparation input differs')
        statuses = reconcile.outcomes(prep,[r['id'] for r in local['items']])
        selected = {k for k,v in statuses.items() if v=='selected'}
        if len(selected)!=prep['selected_count']:
            raise ValueError('Recovery selected count differs')
        # Verify the original inputs again after preparation, including nonselected files.
        after,_,_,_ = diagnose(directory,resolved,acquisition_pin=acquisition_pin,
                               resolved_pin=resolved_pin)
        if after != report:
            raise ValueError('Original acquisition changed during recovery')
        eligible, overlaps = [], []
        conversions = qual.local_json(bundle/'conversions.json')
        if q.digest(conversions)!=prep['conversion_records_sha256'] or len(conversions)!=len(selected):
            raise ValueError('Recovery conversion evidence differs')
        if selected:
            selection = qual.local_json(bundle/'selection.json')
            prepared = qual.local_json(bundle/'prepared.json')
            if (q.digest(selection)!=prep['selection_sha256']
                    or q.digest(prepared)!=prep['prepared_sha256']
                    or selection['rights_acknowledgement']!=resolved['rights_acknowledgement']
                    or saa.prepare(bundle/'archive',selection)!=prepared
                    or {r['id'] for r in prepared['items']}!=selected):
                raise ValueError('Recovery inventory differs from preparation receipt')
            for item,conversion in zip(prepared['items'],conversions):
                spec = specs[item['id']]
                if (q.digest(conversion)!=item['conversion_evidence_sha256']
                        or item['source_group_sha256']!=spec['source_group_sha256']
                        or item['source_audio_sha256']!=spec['audio']['sha256']
                        or item['transcription_sha256']!=(spec['transcription']['sha256']
                                                         if spec['transcription'] else None)):
                    raise ValueError('Recovered item differs from publisher pins')
                matches = [k for k in prior if item[k] in prior[k]]
                if matches:
                    overlaps.append({'id':item['id'],'identities':matches})
                else:
                    eligible.append(item['id'])
                for key in prior:
                    prior[key].add(item[key])
        elif prep['selection_sha256'] is not None or prep['prepared_sha256'] is not None:
            raise ValueError('Unexpected empty recovery inventory')
        inventory = annotation_inventory(bundle/'archive',selection,prepared,eligible) if eligible else None
        if inventory is not None:
            saa.write_new(output/'annotation-prepared.json',inventory)
        result = {'schema':RECOVERY,'diagnostics_sha256':diagnostics_pin,
                  'acquisition_report_sha256':acquisition_pin,
                  'resolved_selection_sha256':resolved_pin,
                  'preparation_report_sha256':q.digest(prep),
                  'annotation_prepared_sha256':q.digest(inventory) if inventory else None,
                  'prepared_count':len(selected),'nonoverlapping_candidate_count':len(eligible),
                  'private_nonoverlapping_ids':eligible,'private_overlaps':overlaps,
                  'requires_reference_review':True,'ledger_credit_authorized':False,
                  'training_authorized':False}
        saa.write_new(output/'diagnostics.json',diagnostics)
        saa.write_new(output/'recovery.json',result)
    except BaseException:
        shutil.rmtree(output)
        raise
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command',required=True)
    for name in ('diagnose','recover'):
        s = sub.add_parser(name)
        for key in ('acquisition','resolved','output'):
            s.add_argument('--'+key,type=Path,required=True)
        for key in ('acquisition','resolved'):
            s.add_argument('--'+key+'-sha256',required=True)
        if name=='recover':
            s.add_argument('--diagnostics',type=Path,required=True)
            s.add_argument('--diagnostics-sha256',required=True)
            s.add_argument('--limit',type=int,default=saa.MAX_ITEMS)
    args = p.parse_args()
    resolved = qual.local_json(args.resolved)
    pins = dict(acquisition_pin=args.acquisition_sha256,resolved_pin=args.resolved_sha256)
    if args.command=='diagnose':
        result = build_diagnostics(args.acquisition,resolved,args.output,**pins)
    else:
        result = recover(args.acquisition,resolved,qual.local_json(args.diagnostics),args.output,
                         diagnostics_pin=args.diagnostics_sha256,limit=args.limit,**pins)
    print(json.dumps({k:v for k,v in result.items() if not k.startswith('private_')} |
                     {'report_sha256':q.digest(result)},sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
