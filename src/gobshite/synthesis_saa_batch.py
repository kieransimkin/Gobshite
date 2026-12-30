"""Bounded private preparation of already acquired SAA reference recordings.

No download, speaker identification, resampling, annotation or training.
An operator freezes the candidate order and supplies source-group evidence.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from . import synthesis_saa_reference as saa
from . import synthesis_qualification as q
from . import synthesis_pronunciation_qualification as qual

SCHEMA='gobshite.saa-local-candidates.v1'
REPORT='gobshite.saa-local-preparation.v1'
CONVERSION='gobshite.saa-local-conversion.v1'
MAX_CANDIDATES=128
MAX_BUNDLE_BYTES=512*1024**2
TIMEOUT=30


class Ineligible(ValueError):
    """A candidate-level rejection, rather than a fatal batch error."""


def executable(name):
    path=shutil.which(name)
    if path is None:
        raise FileNotFoundError('Install local '+name)
    path=Path(path).resolve()
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024**2),b''):
            h.update(chunk)
    version=subprocess.run([str(path),'-version'],capture_output=True,
                           check=True,timeout=TIMEOUT).stdout.decode('utf-8',errors='replace')
    return path,{'sha256':h.hexdigest(),'version':version.splitlines()[0]}


def toolchain():
    return {name:executable(name) for name in ('ffprobe','ffmpeg')}


def checked_run(argv):
    try:
        return subprocess.run(argv,capture_output=True,check=True,timeout=TIMEOUT).stdout
    except subprocess.TimeoutExpired as exc:
        raise Ineligible('decoder-timeout') from exc
    except subprocess.CalledProcessError as exc:
        raise Ineligible('decoder-error') from exc


def decode(source,destination,tools):
    """Decode native channels/rate; the 91 s limit is a rejection sentinel."""
    fmt=source.suffix.lower().lstrip('.')
    if fmt not in ('flac','mp3'):
        raise Ineligible('unsupported-container')
    probe_args=['-v','error','-protocol_whitelist','file,pipe','-f',fmt,
                '-select_streams','a','-show_entries','stream=codec_name,sample_rate,channels',
                '-of','json',str(source)]
    try:
        obj=json.loads(checked_run([str(tools['ffprobe'][0]),*probe_args]))
        streams=obj['streams']
        if len(streams)!=1:
            raise ValueError
        stream=streams[0]
        rate,channels=int(stream['sample_rate']),stream['channels']
        if (stream['codec_name']!=fmt or type(channels) is not int
                or rate<=0 or channels<=0):
            raise ValueError
    except (ValueError,KeyError,TypeError) as exc:
        if isinstance(exc,Ineligible):
            raise
        raise Ineligible('invalid-audio-stream') from exc
    if not 24000<=rate<=96000:
        raise Ineligible('unsupported-native-rate')
    if channels not in (1,2):
        raise Ineligible('unsupported-channels')
    args=['-nostdin','-v','error','-xerror','-n','-protocol_whitelist','file,pipe',
          '-f',fmt,'-i',str(source),'-map','0:a:0','-vn','-sn','-dn',
          '-t','91','-c:a','pcm_s16le','-f','wav',str(destination)]
    checked_run([str(tools['ffmpeg'][0]),*args])
    try:
        info,_=saa.wav(destination.parent,destination.name)
    except (ValueError,EOFError,saa.wave.Error) as exc:
        raise Ineligible('unsupported-decoded-duration-or-format') from exc
    if info['rate']!=rate or info['channels']!=channels:
        raise Ineligible('native-format-changed')
    return info,{'input_format':fmt,'native_rate':rate,'native_channels':channels,
                 'decoder_policy':'native-pcm16-91s-sentinel-v1',
                 'toolchain':{name:meta for name,(_,meta) in tools.items()}}


def validate(doc):
    if (not isinstance(doc,dict) or set(doc)!={'schema','rights_acknowledgement','items'}
            or doc['schema']!=SCHEMA):
        raise ValueError('Expected explicit ordered local candidate manifest')
    q.attested(doc['rights_acknowledgement'])
    rows=doc['items']
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_CANDIDATES:
        raise ValueError('Require 1–128 candidate recordings')
    ids=set()
    for row in rows:
        if (not isinstance(row,dict) or set(row)!={'id','source_audio','transcription','source_group_sha256'}
                or not isinstance(row['id'],str) or not saa.IDENT.fullmatch(row['id'])
                or row['id'] in ids):
            raise ValueError('Invalid or duplicate candidate ID')
        ids.add(row['id'])
        q.sha(row['source_group_sha256'])
        for field in ('source_audio','transcription'):
            value=row[field]
            if value is None and field=='transcription':
                continue
            if not isinstance(value,str) or not 1<=len(value)<=512:
                raise ValueError('Invalid candidate relative path')
            path=Path(value)
            if path.is_absolute() or '..' in path.parts or not path.parts:
                raise ValueError('Candidate path must remain below source root')
    return rows


def copy_input(root,name,destination,limit,suffixes):
    try:
        path=saa.relative(root,name)
        if path.suffix.lower() not in suffixes:
            raise Ineligible('unsupported-input-extension')
        raw=saa.read(path,limit)
    except (ValueError,FileNotFoundError) as exc:
        if isinstance(exc,Ineligible):
            raise
        raise Ineligible('missing-or-invalid-input') from exc
    destination.write_bytes(raw)
    # Check again after copying to detect a changed source in this run.
    try:
        current=saa.read(saa.local(path),limit)
    except (ValueError,FileNotFoundError) as exc:
        raise Ineligible('source-changed') from exc
    if saa.digest(current)!=saa.digest(raw):
        raise Ineligible('source-changed')
    return saa.digest(raw),len(raw)


def build(root,doc,destination,*,limit=saa.MAX_ITEMS,tools=None,decoder=decode):
    """Create a new bundle with archive/, selection, prepared and evidence.

    Rejected and unexamined candidates remain in the private report. No
    existing archive or result is modified. First eligible item per supplied
    source group wins, in predeclared candidate order.
    """
    root=saa.local(root,True)
    candidates=validate(doc)
    if type(limit) is not int or not 1<=limit<=saa.MAX_ITEMS:
        raise ValueError('Bound reference batch to 1–32 recordings')
    destination=Path(destination)
    if (not destination.is_absolute() or destination.resolve()!=destination
            or destination.exists() or destination.is_symlink()
            or not destination.parent.is_dir() or destination.is_relative_to(root)
            or root.is_relative_to(destination)):
        raise ValueError('Require a new private bundle outside input root')
    tools=toolchain() if tools is None else tools
    destination.mkdir(mode=0o700)
    archive=destination/'archive'
    try:
        archive.mkdir(mode=0o700)
        selected=[]
        outcomes=[]
        conversions=[]
        groups=set()
        originals=set()
        decoded=set()
        used=0
        for row in candidates:
            ident=row['id']
            outcome={'id':ident}
            outcomes.append(outcome)
            if len(selected)>=limit:
                outcome['status']='not-examined-batch-full'
                continue
            if row['source_group_sha256'] in groups:
                outcome['status']='not-examined-group-already-selected'
                continue
            folder=archive/ident
            folder.mkdir(mode=0o700)
            try:
                suffix=Path(row['source_audio']).suffix.lower()
                if suffix not in ('.flac','.mp3'):
                    raise Ineligible('unsupported-container')
                source=folder/('original'+suffix)
                pin,size=copy_input(root,row['source_audio'],source,saa.MAX_AUDIO,('.flac','.mp3'))
                if pin in originals:
                    raise Ineligible('duplicate-original')
                transcript=None
                transcript_pin=None
                if row['transcription'] is not None:
                    transcript=folder/'transcription.txt'
                    transcript_pin,n=copy_input(root,row['transcription'],transcript,
                                                saa.MAX_TRANSCRIPT,('.txt',))
                    size+=n
                output=folder/'decoded.wav'
                info,recipe=decoder(source,output,tools)
                # Validate decoder output independently of recipe claims.
                actual,_=saa.wav(archive,output.relative_to(archive).as_posix())
                if actual!=info or info['rate']<24000:
                    raise Ineligible('decoder-evidence-mismatch')
                size+=output.stat().st_size
                if used+size>MAX_BUNDLE_BYTES:
                    raise Ineligible('bundle-byte-budget')
                if info['pcm_sha256'] in decoded:
                    raise Ineligible('duplicate-decoded-pcm')
                if saa.digest(saa.read(source,saa.MAX_AUDIO))!=pin:
                    raise Ineligible('source-changed')
                if transcript is not None and saa.digest(saa.read(transcript,saa.MAX_TRANSCRIPT))!=transcript_pin:
                    raise Ineligible('transcription-changed')
                evidence={'schema':CONVERSION,'source_audio_sha256':pin,
                          'transcription_sha256':transcript_pin,**info,'recipe':recipe}
                evidence_pin=q.digest(evidence)
                selected.append({'id':ident,'source_audio':source.relative_to(archive).as_posix(),
                    'source_audio_sha256':pin,'wav':output.relative_to(archive).as_posix(),
                    'transcription':transcript.relative_to(archive).as_posix() if transcript else None,
                    'source_group_sha256':row['source_group_sha256'],
                    'conversion_evidence_sha256':evidence_pin})
                conversions.append(evidence)
                groups.add(row['source_group_sha256'])
                originals.add(pin)
                decoded.add(info['pcm_sha256'])
                used+=size
                outcome['status']='selected'
            except Ineligible as exc:
                shutil.rmtree(folder)
                outcome['status']=str(exc)
        selection={'schema':saa.SELECTION,'rights_acknowledgement':doc['rights_acknowledgement'],
                   'items':selected}
        prepared=saa.prepare(archive,selection) if selected else None
        report={'schema':REPORT,'input_sha256':q.digest(doc),'candidate_count':len(candidates),
                'selected_count':len(selected),'selected_bytes':used,
                'selection_sha256':q.digest(selection) if selected else None,
                'prepared_sha256':q.digest(prepared) if prepared else None,
                'conversion_records_sha256':q.digest(conversions),
                'status_counts':dict(Counter(r['status'] for r in outcomes)),
                'private_outcomes':outcomes,'source_group_independence_verified':False,
                'source_conversion_verified':False,'training_authorized':False}
        saa.write_new(destination/'candidates.json',doc)
        saa.write_new(destination/'conversions.json',conversions)
        if selected:
            saa.write_new(destination/'selection.json',selection)
            saa.write_new(destination/'prepared.json',prepared)
        saa.write_new(destination/'report.json',report)
        return report
    except BaseException:
        shutil.rmtree(destination)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--candidates',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--limit',type=int,default=saa.MAX_ITEMS)
    args=parser.parse_args()
    report=build(args.root,qual.local_json(args.candidates),args.output,limit=args.limit)
    print(json.dumps({k:v for k,v in report.items() if k!='private_outcomes'},sort_keys=True))
    return 0 if report['selected_count'] else 2


if __name__=='__main__':
    raise SystemExit(main())
