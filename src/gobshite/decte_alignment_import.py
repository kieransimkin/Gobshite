"""Host-local DECTE interview import, retaining publisher interval alignment.

The input must be an individually provisioned, self-contained TEI interview.
No external entities are resolved and no audio is decoded or admitted.
"""
import argparse
import json
from pathlib import Path
import re
import wave
import xml.etree.ElementTree as ET

from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from .dataset import write_jsonl

SCHEMA='gobshite.decte-interview-alignment.v1'
SOURCE='https://research.ncl.ac.uk/decte/corpus.htm'
XML_ID='{http://www.w3.org/XML/1998/namespace}id'
NS='{http://www.tei-c.org/ns/1.0}'
INTERVIEW=re.compile(r'decte(?:n1(?:tls[gn][0-9]{2}|pvc[0-9]{2})|n2y[0-9]{2}i[0-9]{3})')
MAX_XML=8*1024**2
MAX_AUDIO=1024**3
MAX_NODES=100000
MAX_INTERVALS=1000
MAX_DEPTH=32
MAX_SECONDS=20000
require=manager.require


def tag(node):
    return node.tag.removeprefix(NS)


def children(node,name):
    return [child for child in node if tag(child)==name]


def exactly(node,name):
    found=children(node,name)
    require(len(found)==1,'Missing or ambiguous TEI '+name)
    return found[0]


def parse(raw,*,interview):
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_XML,'Invalid bounded TEI input')
    # Accept only self-contained UTF-8 XML, not the entity-based master corpus.
    text=raw.decode('utf-8-sig')
    require(not re.search(r'<!\s*(?:DOCTYPE|ENTITY)',text,re.I)
            and '\x00' not in text,'External or declared XML entities prohibited')
    root=ET.fromstring(text)
    stack=[(root,1)]
    ids=set()
    nodes=0
    while stack:
        node,depth=stack.pop()
        nodes+=1
        require(nodes<=MAX_NODES and depth<=MAX_DEPTH,'TEI structure exceeds budget')
        require('}' not in node.tag or node.tag.startswith(NS),'Unexpected XML namespace')
        ident=node.get(XML_ID) or node.get('id')
        if ident is not None:
            require(ident not in ids,'Repeated TEI identity')
            ids.add(ident)
        stack.extend((child,depth+1) for child in node)
    require(tag(root)=='TEI' and root.get(XML_ID)==interview,'Interview identity differs')
    group=exactly(exactly(root,'text'),'group')
    # Publisher documents this representation; never substitute phonetic/tagged text.
    representations=[node for node in children(group,'text')
                     if node.get(XML_ID)==interview+'necteortho']
    require(len(representations)==1,'Missing or ambiguous DECTE orthographic representation')
    body=exactly(representations[0],'body')
    participants=set()
    header=exactly(root,'teiHeader')
    for person in header.iter():
        if tag(person)=='person' and person.get(XML_ID):
            participants.add(person.get(XML_ID))
    intervals=[]
    current=None
    spans=[]
    flags=set()
    pre=0
    anchor_count=0

    def add_text(value,speaker):
        nonlocal pre
        if not value or not value.strip():
            return
        if current is None:
            pre+=len(value.split())
        else:
            if speaker is None:
                flags.add('unattributed-text')
            # Preserve original text fragments including whitespace; no normalization
            # into a reference transcript or inference of exact speaker timing.
            spans.append({'speaker_key':speaker,'text':value})

    def marker(node):
        nonlocal current,spans,flags,anchor_count
        ident=node.get(XML_ID) or node.get('id')
        match=re.fullmatch(re.escape(interview+'necteortho')+r'([0-9]{4,5})',ident or '')
        require(match is not None and not len(node) and not (node.text or '').strip(),
                'Unexpected orthographic anchor')
        offset=int(match.group(1))
        require(offset<=MAX_SECONDS and (current is None or offset>current),
                'Invalid or nonmonotonic anchor offset')
        anchor_count+=1
        require(anchor_count<=MAX_INTERVALS+1,'Alignment interval budget exceeded')
        if current is not None:
            speakers={row['speaker_key'] for row in spans if row['speaker_key'] is not None}
            row_flags=set(flags)
            if len(speakers)>1:
                row_flags.add('multiple-transcribed-speakers')
            if not spans:
                row_flags.add('no-transcribed-text')
            if offset-current!=20:
                row_flags.add('nonstandard-anchor-interval')
            intervals.append({'start_ms':current*1000,'end_ms':offset*1000,
                'transcript_fragments':spans,'speaker_count':len(speakers),
                'flags':sorted(row_flags),'alignment':'publisher-anchor-interval',
                'speaker_isolated':False,'training_eligible':False})
        current=offset
        spans=[]
        flags=set()

    def walk(node,speaker=None):
        name=tag(node)
        if name=='anchor':
            marker(node)
            return
        if name=='u':
            require(speaker is None,'Nested utterance')
            who=node.get('who','')
            require(re.fullmatch(r'#[A-Za-z0-9_-]{1,80}',who) is not None
                    and who[1:] in participants,'Unknown or ambiguous speaker reference')
            speaker=cv.row_hash([interview,who[1:]])
        if name in ('incident','vocal','unclear','gap','pause','note','desc'):
            if current is not None:
                flags.add('publisher-'+name)
            # Do not mistake editorial descriptions for spoken text.
            require(not any(tag(child)=='anchor' for child in node.iter()),
                    'Anchor inside editorial markup')
            return
        if name not in ('body','u','p','div','seg','w'):
            if current is not None:
                flags.add('unhandled-editorial-markup')
            require(not any(tag(child)=='anchor' for child in node.iter()),
                    'Anchor inside unsupported markup')
            return
        add_text(node.text,speaker)
        for child in node:
            walk(child,speaker)
            add_text(child.tail,speaker)

    walk(body)
    return {'anchor_count':anchor_count,'intervals':intervals,
            'unbounded_prefix_words':pre,
            'unbounded_suffix_words':sum(len(row['text'].split()) for row in spans),
            'alignment_status':'anchor-intervals-present' if intervals else 'no-closed-intervals'}


def import_interview(xml,audio,output,*,interview,xml_sha256,audio_sha256,acknowledge=False):
    if acknowledge is not True:
        raise PermissionError('Explicit authorized local research access required')
    require(isinstance(interview,str) and INTERVIEW.fullmatch(interview),'Invalid DECTE interview ID')
    xml=manager.canonical(xml)
    audio=manager.canonical(audio)
    output=manager.canonical(output,missing=True)
    require(xml!=audio and output not in (xml,audio) and not output.exists()
            and xml.suffix.lower()=='.xml' and audio.suffix.lower() in ('.wav','.mp3')
            and 0<xml.stat().st_size<=MAX_XML and 0<audio.stat().st_size<=MAX_AUDIO,
            'Invalid local interview files or output')
    with xml.open('rb') as stream:
        raw=stream.read(MAX_XML+1)
    require(cv.sha(raw)==manager.pending.pin(xml_sha256),'TEI digest differs')
    require(cv.file_sha(audio)==manager.pending.pin(audio_sha256),'Audio digest differs')
    parsed=parse(raw,interview=interview)
    audio_metadata={'format':audio.suffix.lower()[1:],'duration_ms':None,
                    'sample_rate':None,'channels':None,'duration_basis':'not-inspected'}
    if audio.suffix.lower()=='.wav':
        with wave.open(str(audio),'rb') as wav:
            rate,frames,channels=wav.getframerate(),wav.getnframes(),wav.getnchannels()
            require(rate>0 and frames>0 and channels>0,'Invalid WAV header')
        require(all(row['end_ms']*rate<=frames*1000 for row in parsed['intervals']),
                'Publisher anchor exceeds WAV header duration')
        audio_metadata.update({'duration_ms':frames*1000//rate,'sample_rate':rate,
                               'channels':channels,'duration_basis':'wav-header-only'})
    require(cv.file_sha(xml)==xml_sha256 and cv.file_sha(audio)==audio_sha256,
            'Local interview evidence changed')
    report={'schema':SCHEMA,'publisher':SOURCE,'interview':interview,
            'tei_sha256':xml_sha256,'audio_sha256':audio_sha256,
            'pairing_basis':'operator-supplied-pinned-pair','regional_lead':'north-east',
            'material_kind':'interview-speech','audio_metadata':audio_metadata,
            **parsed,'audio_decoded':False,'accent_confirmed':False,
            'training_eligible':False,'training_authorized':False}
    write_jsonl(output,[report])
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('xml',type=Path)
    parser.add_argument('audio',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--interview',required=True)
    parser.add_argument('--xml-sha256',required=True)
    parser.add_argument('--audio-sha256',required=True)
    parser.add_argument('--acknowledge-source-terms',action='store_true')
    args=parser.parse_args(argv)
    report=import_interview(args.xml,args.audio,args.output,interview=args.interview,
        xml_sha256=args.xml_sha256,audio_sha256=args.audio_sha256,
        acknowledge=args.acknowledge_source_terms)
    print(json.dumps({'intervals':len(report['intervals']),
        'anchor_count':report['anchor_count'],'alignment_status':report['alignment_status'],
        'training_authorized':False},sort_keys=True))


if __name__=='__main__':
    main()
