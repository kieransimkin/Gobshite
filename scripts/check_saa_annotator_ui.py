"""Browser smoke and screenshot reproduction using synthetic PCM only.

Run with locally provisioned Playwright/Chromium. Does not install a browser.
The fixture bridge is for restricted test environments only; ordinary use
tests a real file URL and the browser's actual WebCrypto implementation.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import tempfile
import wave

from playwright.sync_api import sync_playwright, expect


def check(resource, screenshot, chromium, fixture_bridge, navigation=False):
    rate=24000
    frames=6*rate
    with tempfile.TemporaryDirectory(prefix='gobshite-saa-ui-') as tmp:
        root=Path(tmp)
        pcm=bytearray()
        for i in range(frames):
            t=i/rate
            envelope=sum(math.exp(-((t-c)/w)**2)*a for c,w,a in (
                (.6,.16,.45),(1.1,.13,.3),(1.7,.2,.56),(2.3,.12,.35),
                (3,.18,.5),(3.5,.1,.28),(4.4,.25,.6),(5.1,.13,.4)))
            pcm+=struct.pack('<h',int(21000*envelope*(
                math.sin(t*2*math.pi*197)+.3*math.sin(t*2*math.pi*293))/1.3))
        wav=root/'fixture.wav'
        with wave.open(str(wav),'wb') as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(rate)
            stream.writeframes(pcm)
        sha=hashlib.sha256(wav.read_bytes()).hexdigest()
        wrong=root/'wrong.wav'
        wrong.write_bytes(wav.read_bytes()+b'changed')
        tasks=[]
        for family,word,a,b in (
            ('saa-brother','brother',['b','ɹ','ʊ','ð','ə'],['b','ɹ','ʌ','ð','ə']),
            ('saa-ask','ask',['a','s','k'],['ɑː','s','k']),
            ('saa-snake','snake',['s','n','eː','k'],['s','n','eɪ','k']),
            ('goat','go',['ɡ','oː'],['ɡ','əʊ']),
            ('saa-store','store',['s','t','ɔː','ɹ'],['s','t','ɔː']),
        ):
            tasks.append(dict(id='synthetic-01',family=family,word=word,a=a,b=b,
                 rate=rate,channels=1,frames=frames,wav_sha256=sha,
                 filename='fixture.wav',status='annotation-required'))
        data={'prepared_sha256':'a'*64,'annotation_protocol_sha256':'b'*64,
              'evidence_class':'synthetic','tasks':tasks}
        if navigation:
            data['navigation_hints_sha256']='c'*64
            for t in tasks:
                t['navigation']={'status':'available','viewport':[rate,4*rate]} if t['word']=='brother' else {'status':'no-match','viewport':None}
        html=resource.read_text(encoding='utf-8').replace(
            '__INITIAL_JSON__',json.dumps(data,ensure_ascii=False))
        page_path=root/'demo.html'
        page_path.write_text(html,encoding='utf-8')
        with sync_playwright() as pw:
            options={'headless':True}
            if chromium:
                options['executable_path']=chromium
            browser=pw.chromium.launch(**options)
            try:
                page=browser.new_page(viewport={'width':1240,'height':820},accept_downloads=True)
                errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                if fixture_bridge:
                    page.expose_function('fixtureSha256',
                        lambda values:list(hashlib.sha256(bytes(values)).digest()))
                def load():
                    if fixture_bridge:
                        # about:blank is not secure. This injected test-only
                        # bridge checks real bytes but does not test WebCrypto.
                        page.set_content(html.replace("'use strict';",
                          "'use strict'; Object.defineProperty(crypto,'subtle',{configurable:true,value:{digest:async (_,bytes)=>new Uint8Array(await fixtureSha256([...new Uint8Array(bytes)])).buffer}});"))
                    else:
                        page.goto(page_path.as_uri())
                load()
                page.locator('#wav').set_input_files(str(wrong))
                expect(page.locator('#status')).to_have_text(re.compile('Wrong file'))
                expect(page.locator('#save')).to_be_disabled()
                page.locator('#wav').set_input_files(str(wav))
                expect(page.locator('#verify')).to_have_text(re.compile('^Verified'))
                expect(page.locator('#save')).to_be_disabled()
                if navigation:
                    expect(page.locator('#locate')).to_be_enabled()
                    page.locator('#locate').click()
                    assert page.locator('#start').input_value()==page.locator('#end').input_value()==''
                    expect(page.locator('#save')).to_be_disabled()
                    assert '1.000 – 4.000 s' in page.locator('#scale').inner_text()
                    assert not page.locator('input[name=reference]:checked').count()
                    if screenshot:
                        page.screenshot(path=str(screenshot),full_page=True)
                else:
                    expect(page.locator('#locate')).to_be_hidden()
                page.locator('#start').fill('24000')
                page.locator('#end').fill('33600')
                page.locator('input[value=a]').check()
                expect(page.locator('#save')).to_be_enabled()
                if navigation:
                    page.locator('#locate').click()
                    assert page.locator('#start').input_value()=='24000'
                    assert page.locator('#end').input_value()=='33600'
                    assert page.locator('input[value=a]').is_checked()
                page.locator('#play').click()
                expect(page.locator('#audio')).to_have_attribute('src',re.compile('^blob:'))
                for _ in range(50):
                    duration=page.locator('#audio').evaluate('(a)=>a.duration')
                    if duration is not None and math.isfinite(duration):
                        break
                    page.wait_for_timeout(100)
                assert abs(duration-.4)<.0001
                page.locator('#audio').evaluate('(a)=>a.pause()')
                page.locator('#save').click()
                expect(page.locator('#word')).to_have_text(re.compile('^ask'))
                page.locator('#start').fill('27000')
                page.locator('#end').fill('35000')
                page.locator('input[value=a]').check()
                page.locator('#save').click()
                expect(page.locator('#status')).to_have_text(re.compile('overlaps'))
                page.locator('#start').fill('38400')
                page.locator('#end').fill('45600')
                page.locator('input[value=ambiguous]').check()
                if navigation:
                    expect(page.locator('#locate')).to_be_disabled()
                elif screenshot:
                    page.screenshot(path=str(screenshot),full_page=True)
                page.locator('#save').click()
                expect(page.locator('#word')).to_have_text(re.compile('^snake'))
                with page.expect_download() as download:
                    page.locator('#download').click()
                review=root/'review.json'
                download.value.save_as(review)
                doc=json.loads(review.read_text(encoding='utf-8'))
                assert len(doc['decisions'])==2
                if navigation:
                    assert doc['navigation_hints_sha256']=='c'*64
                else:
                    assert 'navigation_hints_sha256' not in doc
                if fixture_bridge:
                    page.goto('about:blank')
                load()
                page.locator('#resume').set_input_files(str(review))
                expect(page.locator('#progressText')).to_have_text(re.compile('^2 / 5'))
                expect(page.locator('#word')).to_have_text(re.compile('^snake'))
                assert not errors,errors
                print('PASS: wrong-file veto, selection playback (0.4 s), overlap veto, '
                      'next task, export/resume, no page errors; '
                      + ('fixture hash bridge' if fixture_bridge else 'real file WebCrypto'))
            finally:
                browser.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chromium',help='Existing local Chromium executable')
    parser.add_argument('--screenshot',type=Path)
    parser.add_argument('--fixture-bridge',action='store_true',
                        help='Test only: restricted browser fixture, not a real file-origin test')
    parser.add_argument('--navigation',action='store_true',help='Exercise optional coarse navigation hints')
    args=parser.parse_args()
    if args.screenshot and (args.screenshot.exists() or not args.screenshot.parent.is_dir()):
        raise ValueError('Require a new screenshot output')
    resource=Path(__file__).resolve().parents[1]/'src/gobshite/data/saa_annotator.html'
    check(resource,args.screenshot,args.chromium,args.fixture_bridge,args.navigation)


if __name__=='__main__':
    main()
