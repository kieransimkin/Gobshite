"""Exercise the workbench timer handlers in Chromium with a deterministic clock.

These are synthetic interaction tests, not human effort measurements.
Install Playwright and Chromium to run; Linux CI requires them explicitly.
"""
import json
import os
from pathlib import Path
import shutil

import pytest

HTML = Path(__file__).resolve().parents[1]/'src/gobshite/data/saa_annotator.html'


@pytest.fixture(scope='module')
def browser():
    required = os.environ.get('GOBSHITE_REQUIRE_BROWSER_TESTS') == '1'
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        if required:
            raise
        pytest.skip('Playwright is not installed')
    with sync_playwright() as p:
        system = shutil.which('chromium') or shutil.which('google-chrome')
        executable = system or p.chromium.executable_path
        if not Path(executable).is_file():
            if required:
                pytest.fail('Chromium is required for workbench qualification')
            pytest.skip('Install Chromium with python -m playwright install chromium')
        b = p.chromium.launch(executable_path=executable, headless=True)
        try:
            yield b
        finally:
            b.close()


CLOCK = """
let now=0,hidden=false,focused=true;
Object.defineProperty(performance,'now',{value:()=>now});
Object.defineProperty(document,'hidden',{get:()=>hidden});
Object.defineProperty(document,'hasFocus',{value:()=>focused});
"""


@pytest.fixture
def page(browser):
    """Execute the exact current handler source inside a small real DOM."""
    p = browser.new_page(accept_downloads=True)
    try:
        source = HTML.read_text(encoding='utf-8')
        timer = source[source.index('const effort=new Map()'):source.index('function status(')]
        download = next(line for line in source.splitlines()
                        if line.startswith("$('download').onclick"))
        html = ''.join(f'<button id="{i}"></button>' for i in
                       ('effortToggle','effortExport','download','effortPanel','resume','effortTime'))
        prefix = """
const data={measure_effort:true}, $=id=>document.getElementById(id);
const tasks=[{id:'first',family:'goat'},{id:'second',family:'goat'}],
      key=t=>t.id+'|'+t.family, decisions=new Map(),review={schema:'synthetic'};
let index=0,dirty=false;
function status(){}
"""
        p.set_content(html+'<script>'+prefix+CLOCK+timer+download+'effortDisplay();</script>')
        yield p
    finally:
        p.close()


def start(p):
    p.locator('#effortToggle').click()


def advance(p,ms):
    p.evaluate('(ms)=>{now+=ms}',ms)


def state(p):
    return p.evaluate('({started,timingKey,rows:[...effort.entries()]})')


def test_pagehide_pauses(page):
    start(page)
    advance(page,1234)
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide'))")
    assert state(page)['started'] is None
    assert state(page)['rows'][0][1]['elapsed_ms']==1234


def test_ordinary_export_pauses(page):
    start(page)
    advance(page,300)
    with page.expect_download() as download:
        page.locator('#download').click()
    assert download.value.suggested_filename=='pronunciation-review.json'
    assert state(page)['started'] is None
    assert state(page)['rows'][0][1]['elapsed_ms']==300


def test_hint_only_not_timed(page):
    page.evaluate("effort.set(key(tasks[index]),{elapsed_ms:0,starts:0,hint_uses:1});effortDisplay()")
    assert page.locator('#effortTime').inner_text()=='Not timed'


def test_blur_restart_visibility(page):
    start(page)
    advance(page,300)
    page.evaluate("window.dispatchEvent(new Event('blur'))")
    assert state(page)['started'] is None
    advance(page,3000)
    start(page)
    advance(page,700)
    page.evaluate("hidden=true;document.dispatchEvent(new Event('visibilitychange'))")
    assert state(page)['rows'][0][1]=={'elapsed_ms':1000,'starts':2,'hint_uses':0}
    start(page)
    assert state(page)['started'] is None
    page.evaluate('hidden=false;focused=false')
    start(page)
    assert state(page)['started'] is None


def test_complete_receipt_missing_time_and_zero(page):
    assert page.locator('#effortExport').is_disabled()
    page.evaluate("""effort.set(key(tasks[1]),{elapsed_ms:0,starts:0,hint_uses:1});
      for(const t of tasks) decisions.set(key(t),{id:t.id,family:t.family,status:'excluded'});
      effortDisplay()""")
    start(page)
    with page.expect_download() as download:
        page.locator('#effortExport').click()
    receipt=json.loads(Path(download.value.path()).read_text(encoding='utf-8'))
    assert receipt['clock']=='explicit-foreground-stopwatch-v1'
    assert receipt['tasks']==[
        {'id':'first','family':'goat','elapsed_ms':0,'starts':1,'hint_uses':0},
        {'id':'second','family':'goat','elapsed_ms':None,'starts':0,'hint_uses':1}]
    assert state(page)['started'] is None


def test_complete_workbench_task_switch_and_saved_decision(browser):
    """Full-template integration, including task selection and exclusion save."""
    p=browser.new_page(accept_downloads=True)
    try:
        tasks=[dict(id=ident,family='goat',word='go',a=['g','o'],b=['g','əʊ'],
                    wav_sha256=str(i+1)*64,filename=ident+'.wav',
                    rate=24000,channels=1,frames=96000,status='annotation-required')
               for i,ident in enumerate(('first','second'))]
        data=dict(prepared_sha256='a'*64,annotation_protocol_sha256='b'*64,
                  evidence_class='synthetic',measure_effort=True,tasks=tasks)
        html=HTML.read_text(encoding='utf-8').replace('__INITIAL_JSON__',json.dumps(data))
        html=html.replace("'use strict';","'use strict';"+CLOCK,1)
        p.set_content(html)
        assert p.locator('#resume').is_disabled()
        start(p)
        advance(p,400)
        p.locator('#tasks button').nth(1).click()
        assert state(p)['started'] is None
        assert state(p)['rows'][0][1]['elapsed_ms']==400
        advance(p,900)
        start(p)
        advance(p,600)
        p.locator('#reason').select_option('annotation-unavailable')
        p.locator('#exclude').click()
        assert state(p)['started'] is None
        assert state(p)['rows'][1][1]['elapsed_ms']==600
        assert p.locator('#effortExport').is_disabled()
        p.locator('#reason').select_option('annotation-unavailable')
        p.locator('#exclude').click()
        with p.expect_download() as download:
            p.locator('#effortExport').click()
        receipt=json.loads(Path(download.value.path()).read_text(encoding='utf-8'))
        assert [r['elapsed_ms'] for r in receipt['tasks']]==[400,600]
        assert [r['starts'] for r in receipt['tasks']]==[1,1]
        assert len(receipt['review']['decisions'])==2
    finally:
        p.close()
