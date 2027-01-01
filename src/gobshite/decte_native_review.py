"""Private native DECTE review packages and independently entered word evidence.

No corpus admission, verified acoustic identity or export to a trainer.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import wave

from . import decte_alignment_import as decte
from . import decte_interval_analysis as analysis
from . import licensed_acquisition as manager
from . import licensed_speech_pending as cv
from . import synthesis_audio as native
from . import synthesis_qualification as q
from .dataset import write_jsonl

PACKAGE='gobshite.decte-native-review-package.v1'
ANNOTATION='gobshite.decte-independent-review.v1'
RECEIPT='gobshite.decte-independent-review-receipt.v1'
MAX_ANNOTATION=512*1024
require=manager.require


def pinned(path,pin,limit):
    path=manager.canonical(path)
    q.sha(pin)
    with path.open('rb') as stream:
        raw=stream.read(limit+1)
    require(0<len(raw)<=limit and cv.sha(raw)==pin,'Pinned review input differs')
    def unique(pairs):
        out={}
        for key,value in pairs:
            require(key not in out,'Repeated review evidence key')
            out[key]=value
        return out
    return path,json.loads(raw,object_pairs_hook=unique)


def source(xml,audio,alignment,receipt,*,alignment_sha256,analysis_sha256,
           interval_index,proposal_index,progress=None):
    """Reconstruct the selected proposal from original pinned bytes, not a crop."""
    xml,audio=map(manager.canonical,(xml,audio))
    alignment,doc=pinned(alignment,alignment_sha256,analysis.MAX_RECEIPT)
    receipt,report=pinned(receipt,analysis_sha256,analysis.MAX_RECEIPT)
    require(len({xml,audio,alignment,receipt})==4 and xml.suffix.lower()=='.xml'
            and audio.suffix.lower()=='.wav' and 0<xml.stat().st_size<=decte.MAX_XML
            and 0<audio.stat().st_size<=decte.MAX_AUDIO,'Require separate bounded local inputs')
    require(isinstance(doc,dict) and doc.get('schema')==decte.SCHEMA
            and doc.get('publisher')==decte.SOURCE and doc.get('training_eligible') is False
            and doc.get('training_authorized') is False
            and isinstance(doc.get('interview'),str) and decte.INTERVIEW.fullmatch(doc['interview'])
            and isinstance(report,dict) and report.get('schema')==analysis.SCHEMA
            and report.get('publisher')==decte.SOURCE and report.get('training_authorized') is False
            and report.get('alignment_sha256')==alignment_sha256
            and report.get('audio_sha256')==doc.get('audio_sha256')
            and report.get('tei_sha256')==doc.get('tei_sha256'),'Analysis and publisher bindings differ')
    pins=((xml,q.sha(doc['tei_sha256'])),(audio,q.sha(doc['audio_sha256'])),
          (alignment,alignment_sha256),(receipt,analysis_sha256))
    def unchanged():
        require(all(cv.file_sha(path)==pin for path,pin in pins),'Review source evidence changed')
    with native.activity('Checking pinned DECTE review inputs',progress):
        unchanged()
    with xml.open('rb') as stream:
        parsed=decte.parse(stream.read(decte.MAX_XML+1),interview=doc['interview'])
    require(all(doc.get(k)==v for k,v in parsed.items()),'Publisher alignment replay differs')
    require(type(interval_index) is int and 0<=interval_index<len(parsed['intervals'])
            and type(proposal_index) is int and proposal_index>=0
            and isinstance(report.get('results'),list) and len(report['results'])<=analysis.MAX_BATCH,
            'Invalid review proposal locator')
    matches=[row for row in report['results'] if row['interval_index']==interval_index]
    require(len(matches)==1,'Missing or repeated analysed interval')
    row=matches[0]
    publisher=parsed['intervals'][interval_index]
    obs=row['observation']
    require(row.get('training_eligible') is False and row.get('review')=='pending-research'
            and row['publisher_interval_sha256']==q.digest(publisher)
            and row['publisher_speaker_count']==publisher['speaker_count']
            and row['publisher_flags']==publisher['flags']
            and row['observation_sha256']==q.digest(obs),'Interval evidence differs')
    with wave.open(str(audio),'rb') as wav:
        rate,channels,frames=wav.getframerate(),wav.getnchannels(),wav.getnframes()
        require(wav.getsampwidth()==2 and wav.getcomptype()=='NONE'
                and 8000<=rate<=96000 and channels in (1,2),'Require native PCM16 WAV')
        start,end=publisher['start_ms']*rate//1000,publisher['end_ms']*rate//1000
        require(0<=start<end<=frames and end-start<=30*rate,'Invalid bounded publisher interval')
        wav.setpos(start)
        pcm=wav.readframes(end-start)
    require(len(pcm)==(end-start)*channels*2,'Truncated native recording')
    block=native.Block('decte-'+doc['audio_sha256'],rate,channels,start,start,end,pcm)
    analysis.validate_observation(block,obs)
    proposals=analysis.proposals(block,obs)
    require(row['proposals']==proposals and proposal_index<len(proposals),'Provisional proposal replay differs')
    proposal=proposals[proposal_index]
    clip=block.slice(proposal['start'],proposal['end'])
    require(cv.sha(clip)==proposal['pcm_sha256'],'Native proposal slice differs')
    quality=obs.get('quality')
    contexts=[] if quality is None else [
        r for r in quality['intervals'] if r['start']<proposal['end'] and proposal['start']<r['end']]
    # Retain context, not a fabricated clip-local MOS or a new quality gate.
    meta={'schema':PACKAGE,'analysis_sha256':analysis_sha256,'alignment_sha256':alignment_sha256,
          'tei_sha256':doc['tei_sha256'],'audio_sha256':doc['audio_sha256'],
          'publisher_interval_sha256':q.digest(publisher),'observation_sha256':q.digest(obs),
          'interval_index':interval_index,'proposal_index':proposal_index,
          'proposal_sha256':q.digest(proposal),'source':q.source(block),
          'start':proposal['start'],'end':proposal['end'],'pcm_sha256':proposal['pcm_sha256'],
          'quality_status':'not-analysed' if quality is None else quality['status'],
          'quality_context_count':len(contexts),'quality_context_sha256':q.digest(contexts),
          'review':'pending-independent-listening','training_eligible':False,
          'training_authorized':False}
    hypothesis=' '.join(obs['asr']['words'][i]['text'] for i in proposal['word_indices'])
    return meta,clip,hypothesis,pins,unchanged


def extract(xml,audio,alignment,receipt,output,*,alignment_sha256,analysis_sha256,
            interval_index,proposal_index,acknowledge=False,progress=None):
    if acknowledge is not True:
        raise PermissionError('Require authorized local research listening and clip retention')
    output=manager.canonical(output,directory=True,missing=True)
    require(not output.exists(),'Choose fresh private review package directory')
    meta,pcm,_,pins,unchanged=source(xml,audio,alignment,receipt,
        alignment_sha256=alignment_sha256,analysis_sha256=analysis_sha256,
        interval_index=interval_index,proposal_index=proposal_index,progress=progress)
    require(not any(manager.overlap(output,path) for path,_ in pins),'Separate review output from inputs')
    unchanged()
    output.mkdir(mode=0o700)
    # The manifest is the commit marker. A failed attempt leaves no valid package;
    # never overwrite or delete a directory belonging to another process.
    wav=output/'clip.wav'
    with wav.open('xb') as stream, wave.open(stream,'wb') as writer:
        writer.setparams((meta['source']['channels'],2,meta['source']['rate'],0,'NONE','not compressed'))
        writer.writeframes(pcm)
    meta['wav_sha256']=cv.file_sha(wav)
    unchanged()
    write_jsonl(output/'package.json',[meta])
    return meta


def reference_receipt(meta,ref,hypothesis,*,package_sha256,annotation_sha256):
    """Validate an independently entered annotation; return counts/digests only."""
    require(isinstance(ref,dict) and set(ref)=={'schema','package_sha256','listening_evidence_sha256',
             'independent_of_asr','decision','words'} and ref['schema']==ANNOTATION
            and ref['package_sha256']==package_sha256 and ref['independent_of_asr'] is True
            and ref['decision'] in ('usable-for-further-review','reject','uncertain')
            and isinstance(ref['words'],list) and len(ref['words'])<=500,'Invalid independently entered review')
    q.sha(ref['listening_evidence_sha256'])
    last=meta['start']
    for word in ref['words']:
        require(isinstance(word,dict) and set(word)=={'start','end','text'}
                and type(word['start']) is int and type(word['end']) is int
                and last<=word['start']<word['end']<=meta['end']
                and isinstance(word['text'],str) and len(word['text'])<=100
                and len(q.tokens(word['text']))==1,'Invalid independently annotated native word')
        last=word['end']
    require(ref['decision']!='usable-for-further-review' or bool(ref['words']),
            'Usable review requires independent transcript words')
    reference=' '.join(word['text'] for word in ref['words'])
    return {'schema':RECEIPT,'package_sha256':package_sha256,'annotation_sha256':annotation_sha256,
            'analysis_sha256':meta['analysis_sha256'],'alignment_sha256':meta['alignment_sha256'],
            'pcm_sha256':meta['pcm_sha256'],'decision':ref['decision'],
            'reference_words':len(ref['words']),
            'reference_word_error_rate':q.word_error(reference,hypothesis) if reference else None,
            'independence_basis':'operator-attested-listening',
            'alignment_verified':False,'speaker_verified':False,'calibrated_quality_verified':False,
            'training_eligible':False,'training_authorized':False}


def review(xml,audio,alignment,receipt,package,annotation,output,*,
           alignment_sha256,analysis_sha256,package_sha256,annotation_sha256,
           acknowledge=False,progress=None):
    if acknowledge is not True:
        raise PermissionError('Require authorized local research review')
    package=manager.canonical(package,directory=True)
    package_path,meta=pinned(package/'package.json',package_sha256,analysis.MAX_RECEIPT)
    annotation,ref=pinned(annotation,annotation_sha256,MAX_ANNOTATION)
    output=manager.canonical(output,missing=True)
    require(not output.exists() and not manager.overlap(output,package)
            and not manager.overlap(annotation,package) and output!=annotation,
            'Separate immutable package, annotation and new review output')
    require(isinstance(meta,dict) and meta.get('schema')==PACKAGE,'Invalid review package')
    expected,pcm,hypothesis,pins,unchanged=source(xml,audio,alignment,receipt,
        alignment_sha256=alignment_sha256,analysis_sha256=analysis_sha256,
        interval_index=meta['interval_index'],proposal_index=meta['proposal_index'],progress=progress)
    require(not any(manager.overlap(output,path) for path,_ in pins),'Separate review output from inputs')
    wav=manager.canonical(package/'clip.wav')
    require(0<wav.stat().st_size<=native.MAX_NATIVE_BYTES,'Invalid bounded review WAV')
    expected['wav_sha256']=cv.file_sha(wav)
    require(meta==expected,'Review package differs from exact replay')
    rate,channels,frames=native.wav_info(wav,max_seconds=20)
    with wave.open(str(wav),'rb') as reader:
        retained=reader.readframes(frames)
    require((rate,channels,frames)==(meta['source']['rate'],meta['source']['channels'],meta['end']-meta['start'])
            and retained==pcm,'Review clip differs from native source')
    result=reference_receipt(meta,ref,hypothesis,package_sha256=package_sha256,
                             annotation_sha256=annotation_sha256)
    unchanged()
    require(cv.file_sha(package_path)==package_sha256 and cv.file_sha(wav)==meta['wav_sha256']
            and cv.file_sha(annotation)==annotation_sha256,'Review inputs changed')
    write_jsonl(output,[result])
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    for command in ('extract','review'):
        p=sub.add_parser(command)
        for field in ('xml','audio','alignment','receipt'):
            p.add_argument(field,type=Path)
        if command=='review':
            p.add_argument('package',type=Path)
            p.add_argument('annotation',type=Path)
            p.add_argument('--package-sha256',required=True)
            p.add_argument('--annotation-sha256',required=True)
        else:
            p.add_argument('--interval',type=int,required=True)
            p.add_argument('--proposal',type=int,required=True)
        p.add_argument('output',type=Path)
        p.add_argument('--alignment-sha256',required=True)
        p.add_argument('--analysis-sha256',required=True)
        p.add_argument('--acknowledge-source-terms',action='store_true')
    a=parser.parse_args(argv)
    common={'alignment_sha256':a.alignment_sha256,'analysis_sha256':a.analysis_sha256,
            'acknowledge':a.acknowledge_source_terms}
    if a.command=='extract':
        result=extract(a.xml,a.audio,a.alignment,a.receipt,a.output,
                       interval_index=a.interval,proposal_index=a.proposal,**common)
        summary={'frames':result['end']-result['start'],'training_authorized':False}
    else:
        result=review(a.xml,a.audio,a.alignment,a.receipt,a.package,a.annotation,a.output,
                      package_sha256=a.package_sha256,annotation_sha256=a.annotation_sha256,**common)
        summary={'decision':result['decision'],'reference_words':result['reference_words'],
                 'training_authorized':False}
    print(json.dumps(summary,sort_keys=True))


if __name__=='__main__':
    main()
