from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path
from threading import Thread
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import pytest

from gobshite.dataset import read_jsonl, write_jsonl
from gobshite.local_api import make_server, MAX_BODY
from gobshite.prosody import compare, load_pronunciations
from gobshite.style import Style
from gobshite.validate import validate
from gobshite.workbench import ModelSettings, Session, batch_file, queue_for_review, request, select_export, resolve_settings


class FixtureBackend:
    def __init__(self, model, **kwargs):
        self.model = model
        self.resolved_revision = 'a'*40
        self.calls = 0

    def generate(self, messages):
        self.calls += 1
        return json.loads(messages[-1]['content'])['source'].replace('complicated', 'a right faff').replace('cold', 'chilly')


def test_session_reuses_model_and_snapshots():
    loads = []
    def factory(*args, **kwargs):
        loads.append((args, kwargs)); return FixtureBackend(*args, **kwargs)
    session = Session(factory=factory)
    settings = ModelSettings()
    style = {'dialect': 'brighton-town-boy'}
    result = session.run(settings, {'source':'The plan is complicated.', 'style':style, 'candidates':2})
    assert len(result['candidates']) == 2 and result['candidates'][0]['validation']['passed']
    assert loads[0][1]['download'] is False and len(loads) == 1
    style['dialect'] = 'scouse'
    assert result['style']['dialect'] == 'brighton-town-boy'
    session.run(settings, {'source':'Cold.'})
    assert len(loads) == 1 and session.backend.calls == 3
    session.run(replace(settings, seed=43), {'source':'Cold.'})
    assert len(loads) == 2
    session.unload(); assert session.backend is None


def test_request_rejects_bad_shapes():
    for data in [{'source':'x', 'candidates':True}, {'source':'x','lyrics':1}, {'source':'x','model':'remote'},
                 {'source':'x'*20001}, {'source':'x','style':{'era':'unknown'}}, {'source':'   '}, {'source':'x','candidates':9}]:
        with pytest.raises(ValueError): request(data)
    _, style, _, lyrics = request({'source':'x','lyrics':True,'style':{'preserve_lines':False}})
    assert lyrics and style.preserve_lines and style.preserve_syllables and style.preserve_rhyme_scheme


def test_lyric_evidence_and_section_validation(owned_tmp):
    path = owned_tmp/'pronunciation.json'
    path.write_text(json.dumps({'light':{'syllables':1,'rhyme':'aɪt','stress':'1'},'night':{'syllables':1,'rhyme':'aɪt','stress':'1'},'day':{'syllables':1,'rhyme':'eɪ','stress':'1'}}),encoding='utf-8')
    dictionary = load_pronunciations(path)
    report = compare('[Verse 1]\nLight\nNight\n\n[Chorus]\nDay', '[Verse 1]\nDay\nNight\n\n[Chorus]\nBlorf', dictionary)
    assert report['layout_matches'] and report['section_labels_match']
    assert report['known_source_rhyme_pairs'] == [{'lines':[2,3],'preserved':False}]
    assert report['lines'][0]['stress_match'] is True and report['lines'][-1]['output']['confidence']=='approximate'
    unknown = compare('Light\nNight', 'Light\nBlorf', dictionary)
    assert unknown['known_source_rhyme_pairs'][0]['preserved'] is None and not unknown['certified']
    assert 'lyric_section_labels_changed' in validate('[Verse]\nHi','[Bridge]\nHi',Style(preserve_syllables=True)).errors
    assert not compare('[Verse]\nHi','[Bridge]\nHi')['section_labels_match']
    path.write_text('{"light":{"syllables":1,"stress":"10"}}',encoding='utf-8')
    with pytest.raises(ValueError): load_pronunciations(path)


def test_export_hash_and_adapter_revision(owned_tmp):
    directory = owned_tmp/'export'; directory.mkdir()
    config = {'peft_type':'LORA','base_model_name_or_path':'google/flan-t5-base','revision':'b'*40}
    (directory/'adapter_config.json').write_text(json.dumps(config),encoding='utf-8')
    (directory/'adapter_model.safetensors').write_bytes(b'not real weights; inventory fixture')
    hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()}
    manifest = {'format':'peft-lora-safetensors','model':config['base_model_name_or_path'],'base_revision':'b'*40,'files_sha256':hashes}
    (directory/'gobshite-export.json').write_text(json.dumps(manifest),encoding='utf-8')
    settings = select_export(directory)
    assert settings.model == config['base_model_name_or_path'] and settings.revision == 'b'*40
    assert resolve_settings(settings).adapter == str(directory.resolve())
    with pytest.raises(ValueError, match='revision'): resolve_settings(replace(settings,revision='c'*40))
    (directory/'adapter_model.safetensors').write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash mismatch'): resolve_settings(settings)
    manifest['files_sha256']['../outside'] = 'b'*64
    (directory/'gobshite-export.json').write_text(json.dumps(manifest),encoding='utf-8')
    with pytest.raises(ValueError, match='Unsafe'): select_export(directory)


def test_batch_atomic_and_review_pending(owned_tmp):
    from gobshite import review
    session = Session(factory=FixtureBackend)
    inp, out = owned_tmp/'source ü.jsonl', owned_tmp/'result ü.jsonl'
    write_jsonl(inp,[{'source':'A complicated plan.','candidates':2},{'source':'Cold weather.','lyrics':True}])
    with pytest.raises(ValueError): batch_file(inp,out,ModelSettings(),session,max_jobs=2)
    assert not out.exists() and session.backend is None
    assert batch_file(inp,out,ModelSettings(),session,max_jobs=3)['candidates']==3
    records = read_jsonl(out)
    assert len(records)==2 and 'prosody' in records[1]['candidates'][0]
    with pytest.raises(FileExistsError): batch_file(inp,out,ModelSettings(),session)
    journal = owned_tmp/'review.sqlite'
    assert queue_for_review(journal,records[0])['added']==2
    assert queue_for_review(journal,records[0])['duplicates']==2
    assert all(row['status']=='pending' and row['original']['provenance']['rights']=='unverified' for row in review.entries(journal))


def test_native_http_loopback_and_auth():
    session = Session(factory=FixtureBackend)
    token = 'secret-token-'+'a'*32
    with pytest.raises(ValueError): make_server(ModelSettings(), token='weak', port=0)
    with make_server(ModelSettings(), token=token, port=0, session=session) as server:
        thread = Thread(target=server.serve_forever,daemon=True); thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        def call(path, data=None, headers=None):
            try:
                with urlopen(Request(base+path, data=data, headers=headers or {}),timeout=5) as response: return response.status,json.load(response)
            except HTTPError as error:
                with error: return error.code,json.load(error)
        try:
            assert server.server_address[0]=='127.0.0.1'
            assert call('/health')[0]==401
            auth={'Authorization':'Bearer '+token}
            assert call('/health',headers={**auth,'Origin':'https://example.invalid'})[0]==403
            assert call('/health',headers={**auth,'Host':'attacker.invalid'})[0]==403
            assert call('/health',headers=auth)==(200,{'status':'ready','model_loaded':False,'local_only':True})
            json_headers={**auth,'Content-Type':'application/json'}
            assert call('/v1/rewrite',b'{',json_headers)[0]==400
            assert call('/v1/rewrite',b'x',{**json_headers,'Content-Length':str(MAX_BODY+1)})[0]==413
            assert call('/v1/rewrite',b'{"source":"x","provider":"remote"}',json_headers)[0]==400
            assert session.backend is None
            status, result=call('/v1/rewrite',json.dumps({'source':'The plan is complicated.','candidates':2}).encode(),json_headers)
            assert status==200 and len(result['candidates'])==2
            assert call('/health',headers=auth)[1]['model_loaded']
        finally:
            server.shutdown(); thread.join(timeout=5)


def test_desktop_offline_workflow():
    tkinter = pytest.importorskip('tkinter')
    from gobshite.desktop import Desktop
    try: root=tkinter.Tk()
    except tkinter.TclError: pytest.skip('No desktop display (run under Xvfb or a real desktop)')
    try:
        app=Desktop(root, session=Session(factory=FixtureBackend), fixture=True)
        app.preset('east-end-cockney','contemporary')
        assert app.get_style().dialect=='east-end-cockney'
        app.fusion(); assert app.get_style().fusion_era=='shakespearean'
        app.set_style(Style(dialect='brighton-town-boy',stupidity=83,protected_terms=('plan',)))
        assert app.get_style().stupidity==83 and app.get_style().protected_terms==('plan',)
        app.source.insert('1.0','The plan is complicated.')
        app.generate()
        deadline=time.monotonic()+5
        while app.busy and time.monotonic()<deadline: root.update(); time.sleep(.02)
        assert not app.busy and app.result is not None
        assert app.output.get('1.0','end-1c')=='The plan is a right faff.'
        assert app.queue_btn.instate(['disabled']) and app.snapshot_btn.instate(['!disabled'])
        app.options.current(2); app.show_result()
        assert app.candidate()['validation']['passed']
    finally: root.destroy()
