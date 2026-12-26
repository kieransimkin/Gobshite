import json
from pathlib import Path

import pytest

from gobshite import batch, ensemble, review
from gobshite.cli import main
from gobshite.dataset import read_jsonl, source_id
from gobshite.style import Style


def row(source='The machine is broken.', output="The gubbins has packed up.", dialect='brighton-town-boy', **kw):
    return {'source_id': source_id(source), 'source': source, 'style': Style(dialect=dialect).to_dict(),
            'output': output, 'review': 'pending', 'provenance': {'origin': 'original', 'rights': 'original'}, **kw}


def setup(owned_tmp, rows):
    journal = owned_tmp / 'review journal ☕.sqlite'
    review.init(journal)
    review.import_rows(journal, rows)
    return journal


def decision(journal, item, *, status='approved', output=None, rights='original', **kw):
    options = {'reviewer': 'test reviewer', 'rights': rights, 'rights_note': 'Original test material',
               'checks': review.CHECKS if status == 'approved' else (),
               'reasons': ['fidelity'] if status == 'rejected' else [], 'output': output,
               'expected_revision': item['decision_id'], **kw}
    return review.decide(journal, item['id'], status=status, **options)


def get(journal, text):
    return next(x for x in review.entries(journal) if x['original']['output'] == text)


def prefer(journal, a, b):
    return review.prefer(journal, a['id'], b['id'], reviewer='test reviewer', reason='More inventive but faithful',
                         chosen_revision=a['decision_id'], rejected_revision=b['decision_id'])


def test_import_pending_dedup_and_filters(owned_tmp):
    a = row(review='approved')
    b = row(dialect='east-end-cockney')
    journal = setup(owned_tmp, [a, b])
    assert review.import_rows(journal, [a, b]) == {'added': 0, 'duplicates': 2}
    assert review.summary(journal)['pending'] == 2
    assert len(review.entries(journal, dialect='brighton-town-boy')) == 1
    assert len(review.queue_groups(journal, dialect='east-end-cockney', status='pending')) == 1
    with pytest.raises(FileExistsError):
        review.init(journal)
    with pytest.raises(ValueError):
        review.import_rows(journal, [row(output='New'), row(source_id='incorrect')])
    assert review.summary(journal)['total'] == 2


def test_edit_review_and_revision_guard(owned_tmp):
    journal = setup(owned_tmp, [row()])
    item = review.entries(journal)[0]
    with pytest.raises(ValueError, match='all manual checks'):
        decision(journal, item, checks=['meaning'])
    result = decision(journal, item, output='Mate, the machine has packed in.')
    fresh = review.entries(journal)[0]
    assert fresh['original']['output'] == row()['output']
    assert fresh['decision']['output'] == 'Mate, the machine has packed in.'
    assert fresh['decision']['provenance']['human_review']['edited']
    assert result['decision_id'] == fresh['decision_id']
    assert not review.queue_groups(journal, status='pending')
    with pytest.raises(ValueError, match='changed since'):
        decision(journal, item)
    assert review.summary(journal)['approved'] == 1
    with pytest.raises(ValueError, match='Reject the original'):
        decision(journal, fresh, status='rejected', output='Different')


def test_approval_rejects_structural_failure_and_unchanged(owned_tmp):
    journal = setup(owned_tmp, [row(source='3 machines have stopped.', output='4 machines are knackered.'), row(output='The machine is broken.')])
    for item in review.entries(journal):
        with pytest.raises(ValueError, match='fails validation'):
            decision(journal, item)
        decision(journal, item, status='rejected')
    assert review.summary(journal)['rejected'] == 2


def test_teacher_rights_require_source_and_output_evidence(owned_tmp):
    synth = {'origin':'synthetic','rights':'unverified','source_provenance':{'origin':'original','rights':'original'},'teacher':{'model':'test'}}
    journal = setup(owned_tmp, [row(provenance=synth), row(output='Another rewrite.', provenance={**synth,'source_provenance':{'rights':'unverified'}})])
    item = get(journal, row()['output'])
    with pytest.raises(ValueError, match='Teacher output'):
        decision(journal, item)
    with pytest.raises(ValueError, match='Rights evidence'):
        decision(journal, item, rights='licensed-for-training', rights_note='')
    decision(journal, item, rights='licensed-for-training', rights_note='Operator verified output licence.')
    with pytest.raises(ValueError, match='Source rights'):
        decision(journal, get(journal, 'Another rewrite.'), rights='licensed-for-training')


def test_preference_same_style_review_rights_and_stale(owned_tmp):
    a, b, c = row(output='The gubbins is knackered.'), row(output='The machine is fine.'), row(output='The machine is borked.', dialect='east-end-cockney')
    journal = setup(owned_tmp, [a,b,c])
    with pytest.raises(ValueError, match='refresh'):
        prefer(journal, get(journal,a['output']), get(journal,b['output']))
    decision(journal, get(journal,a['output']))
    decision(journal, get(journal,b['output']), status='rejected', rights='unverified')
    decision(journal, get(journal,c['output']))
    with pytest.raises(ValueError, match='identical source and full style'):
        prefer(journal,get(journal,a['output']),get(journal,c['output']))
    with pytest.raises(ValueError, match='Both alternatives'):
        prefer(journal,get(journal,a['output']),get(journal,b['output']))
    decision(journal, get(journal,b['output']), status='rejected')
    prefer(journal,get(journal,a['output']),get(journal,b['output']))
    with pytest.raises(ValueError, match='already'):
        prefer(journal,get(journal,a['output']),get(journal,b['output']))
    assert review.summary(journal)['active_preferences'] == 1
    decision(journal,get(journal,a['output']),output='The machine has properly packed up.')
    assert review.summary(journal)['active_preferences'] == 0
    assert review.summary(journal)['superseded_preferences'] == 1


def test_joint_export_one_split_for_sft_dpo(owned_tmp):
    a, b = row(output='The gubbins is knackered.'), row(output='The machine is fine.')
    c, d = row(source='The printer is jammed.', output='The printer has thrown a strop.', dialect='east-end-cockney'), row(source='The printer is jammed.',output='The printer is fine.',dialect='east-end-cockney')
    e = row(output='The machine is proper knackered.',dialect='scouse')
    journal = setup(owned_tmp,[a,b,c,d,e,row(source='A third source.',output='Pending, unreviewed.')])
    for x in [a,c,e]: decision(journal,get(journal,x['output']))
    for x in [b,d]: decision(journal,get(journal,x['output']),status='rejected')
    prefer(journal,get(journal,a['output']),get(journal,b['output']))
    prefer(journal,get(journal,c['output']),get(journal,d['output']))
    out = owned_tmp/'export'
    report = review.export(journal,out)
    assert report['counts']['approved'] == 3 and report['counts']['preferences'] == 2
    train = {r['source_id'] for r in read_jsonl(out/'train.jsonl') + read_jsonl(out/'dpo-train.jsonl')}
    evaluation = {r['source_id'] for r in read_jsonl(out/'eval.jsonl') + read_jsonl(out/'dpo-eval.jsonl')}
    assert train and evaluation and not train & evaluation
    assert len(train | evaluation)==2
    assert len(read_jsonl(out/'dpo-train.jsonl')) == len(read_jsonl(out/'dpo-eval.jsonl')) == 1
    assert read_jsonl(out/'manifest.jsonl')[0] == report
    with pytest.raises(FileExistsError): review.export(journal,out)


def test_conflicting_text_preferences_rejected(owned_tmp):
    # Different provenance can yield text-identical candidates. Opposite labels
    # must not be silently trained against one another.
    a,b=row(output='The gubbins is knackered.'),row(output='The machine has packed up.')
    a2={**a,'provenance':{'origin':'another source','rights':'original'}}
    b2={**b,'provenance':{'origin':'another source','rights':'original'}}
    c=row(source='The printer is jammed.',output='The printer has thrown a strop.')
    journal=setup(owned_tmp,[a,b,a2,b2,c])
    for item in review.entries(journal): decision(journal,item)
    items=review.entries(journal)
    def find(text, origin): return next(x for x in items if x['original']['output']==text and x['original']['provenance']['origin']==origin)
    prefer(journal,find(a['output'],'original'),find(b['output'],'original'))
    prefer(journal,find(b['output'],'another source'),find(a['output'],'another source'))
    with pytest.raises(ValueError,match='Conflicting'):
        review.export(journal,owned_tmp/'out')
    assert not (owned_tmp/'out').exists()


def test_ensemble_plan_no_backend_and_bounded(owned_tmp, monkeypatch):
    rows = [row(),row(dialect='east-end-cockney')]
    teachers = [{'model':'local-test','quantize':True}, {'backend':'flowproviders','model':'approved-model','provider':'groq'}]
    def forbidden(*args, **kwargs): raise AssertionError('Planning must not instantiate a model')
    monkeypatch.setattr('gobshite.backends.FlowBackend', forbidden)
    monkeypatch.setattr('gobshite.backends.LocalBackend', forbidden)
    with pytest.raises(ValueError,match='max-jobs'):
        ensemble.plan(rows,teachers,owned_tmp/'too-many',candidates=2,max_jobs=7)
    assert not (owned_tmp/'too-many').exists()
    out=owned_tmp/'ensemble'
    result=ensemble.plan(rows,teachers,out,candidates=2,max_jobs=8)
    assert result['planned']==8 and result['inference_performed'] is False
    for teacher in result['journals']:
        assert batch.status(out/teacher['journal'])['planned']==4
    with pytest.raises(ValueError,match='Duplicate teacher'):
        ensemble.plan(rows,[teachers[0],teachers[0]],owned_tmp/'dup')
    with pytest.raises(ValueError,match='unsupported fields'):
        ensemble.plan(rows,[{**teachers[1],'api_key':'test'}],owned_tmp/'secret')


def test_review_cli_and_demo(owned_tmp, capsys):
    journal=owned_tmp/'demo.sqlite'
    assert main(['review-init',str(journal)])==0
    demo=Path(__file__).resolve().parents[1]/'examples'/'review-demo.jsonl'
    assert main(['review-import',str(journal),str(demo)])==0
    assert review.summary(journal)['pending']==12
    capsys.readouterr()
    assert main(['review-list',str(journal),'--dialect','brighton-town-boy'])==0
    items=json.loads(capsys.readouterr().out)
    assert len(items)==3
    item=items[0]
    assert main(['review-decide',str(journal),item['id'],'--status','rejected','--reviewer','reviewer','--rights','original','--rights-note','Original demo','--reason','style'])==0
    assert review.summary(journal)['rejected']==1


def test_desktop_workstation_smoke(owned_tmp, monkeypatch):
    tkinter=pytest.importorskip('tkinter')
    try: root=tkinter.Tk()
    except tkinter.TclError: pytest.skip('No desktop display (run under Xvfb or a real desktop)')
    from gobshite.review_gui import Workstation
    rows=[row(output='The machine has packed up.'),row(output='The machine is fine.'),row(dialect='east-end-cockney')]
    journal=setup(owned_tmp,rows)
    errors=[]
    monkeypatch.setattr('gobshite.review_gui.messagebox.showerror',lambda *args,**kwargs: errors.append(args))
    try:
        app=Workstation(root,journal)
        app.priority('brighton-town-boy'); root.update()
        assert len(app.items)==2
        slot=next(i for i,item in enumerate(app.selected) if item['original']['output']==rows[0]['output'])
        app.active.set('AB'[slot]); app.load_review_fields()
        app.reviewer.set('GUI reviewer');app.evidence.set('Original GUI test')
        for check in app.checks.values(): check.set(True)
        app.decide('approved')
        assert not errors
        app.active.set('AB'[1-slot]);app.load_review_fields();app.evidence.set('Original GUI test');app.reason.set('fidelity')
        app.decide('rejected');app.note.set('More faithful')
        app.prefer(slot)
        assert not errors and review.summary(journal)['active_preferences']==1
        app.priority('east-end-cockney');root.update()
        assert len(app.items)==1 and app.selected[1] is None
    finally: root.destroy()
