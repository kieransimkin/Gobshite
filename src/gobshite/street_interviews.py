"""Conservative, review-only filming location and self-reported origin leads.

Inputs are local, timestamped anonymous speaker turns from the downloaded
recording. No diarization, identity inference, geolocation or dialect approval.
"""
import argparse
import json
from pathlib import Path
import re
import unicodedata

from . import youtube_audio as audio

TURNS='gobshite.street-interview-turns.v1'
REPORT='gobshite.street-interview-origin-leads.v1'
PLACES=(
    'Ayr','Bellshill','Govanhill','Glasgow','Kilmarnock','Dundee','Edinburgh',
    'Aberdeen','Inverness','Paisley','Perth','Stirling','Falkirk',
    'Liverpool','Manchester','Blackburn','Leeds','Blackpool','Bolton',
    'Wigan','Preston','Burnley','Chorley','Salford','Oldham','Rochdale',
    'Stockport','Warrington','Ellesmere Port','Chester','Birkenhead',
    'Southport','St Helens','Hull','Sheffield','Bradford','York',
    'Doncaster','Barnsley','Wakefield','Huddersfield','Halifax',
    'Newcastle upon Tyne','Sunderland','Middlesbrough','Gateshead',
    'Nottingham','Derby','Leicester','Chesterfield','Mansfield','Belper',
    'Birmingham','Wolverhampton','Walsall','Coventry','Stoke-on-Trent',
    'Bristol','Bath','Plymouth','Exeter','Portsmouth','Southampton',
    'Brighton','Hastings','Eastbourne','London','Cardiff','Swansea',
    'Newport','Wrexham','Belfast','Derry','Norwich','Ipswich','Cambridge',
    "King's Lynn",'Bury St Edmunds','Lincoln','Grimsby','Carlisle',
    'Durham','South Shields','Reading','Oxford','Canterbury','Truro'
)
INDEX={p.casefold():p for p in PLACES}
ORIGIN_POLICY='bounded-conversational-origin-v2'
ORIGIN='self-reported-origin'
BIRTH='self-reported-birthplace'
UPBRINGING='self-reported-upbringing'
RESIDENCE='self-reported-residence'

PATTERNS=(
    ((BIRTH,UPBRINGING),r"i was born and (?:bred|raised|brought up) in (.+)"),
    ((ORIGIN,),r"(?:i'm|i am) (?:originally )?from (.+?)(?:,? originally)?"),
    ((ORIGIN,),r"originally,? (?:i'm|i am) from (.+)"),
    ((ORIGIN,),r"i come from (.+?)(?:,? originally)?"),
    ((BIRTH,),r"i was born in (.+)"),
    ((UPBRINGING,),r"i (?:grew up|was brought up|was raised) in (.+)"),
    ((RESIDENCE,),r"i (?:live|am living) in (.+?)(?: now)?"),
    ((RESIDENCE,),r"i'm living in (.+?)(?: now)?"),
    ((RESIDENCE,),r"(?:i've|i have) lived in (.+?) all my life"),
)
QUESTIONS={
    'where are you from':ORIGIN,
    'whereabouts are you from':ORIGIN,
    'where are you originally from':ORIGIN,
    'where you from':ORIGIN,
    'whereabouts you from':ORIGIN,
    'where do you come from':ORIGIN,
    'where do you originally come from':ORIGIN,
    'what part of the country are you from':ORIGIN,
    'where were you born':BIRTH,
    'where did you grow up':UPBRINGING,
    'where were you brought up':UPBRINGING,
    'where do you live':RESIDENCE,
    'where are you living now':RESIDENCE,
}


def explicit_claim(value):
    for kinds,pattern in PATTERNS:
        match=re.fullmatch(pattern,value)
        place=INDEX.get(match[1]) if match else None
        if place:
            return [(kind,place,'explicit-first-person') for kind in kinds]
    return []


def extract_claims(value,question_kind=None):
    """Conservative complete-clause grammar, never infer from a place mention.

    All clauses must match. Only the initial clause may borrow a preceding
    question's semantic role; subsequent clauses need an explicit subject.
    """
    value=re.sub(r'^(?:well|yeah|yes|oh)(?:,? )','',value,count=1)
    clauses=re.split(r'(?:,\s*|\s+)(?:but|and)\s+(?=i\b)',value)
    if not 1<=len(clauses)<=3:
        return []
    out=[]
    for i,clause in enumerate(clauses):
        clause=clause.strip(' ,')
        found=explicit_claim(clause)
        if not found and i==0 and question_kind in QUESTIONS.values():
            answer=clause
            if question_kind==ORIGIN:
                answer=re.sub(r'^originally,? ','',answer,count=1)
                answer=re.sub(r'^from ','',answer,count=1)
                answer=re.sub(r',? originally
            place=INDEX.get(answer)
            if place:
                found=[(question_kind,place,'elicited-short-answer')]
        if not found:
            return []
        out.extend(found)
    return out


def normal(value):
    return ' '.join(unicodedata.normalize('NFKC',value).replace('’',"'").casefold().split()).strip(' .?!,;:')


def title_place(title):
    """Use an explicit prefix only; unknown or ambiguous names stay unresolved."""
    prefix=re.split(r'\s*[:–—]\s*|\s+-\s*|-(?=\s)',title,maxsplit=1)[0]
    return INDEX.get(normal(prefix))


def leads(receipt,turns,*,receipt_pin,turns_pin):
    if (receipt.get('schema')!=audio.RECEIPT or audio.digest(receipt)!=receipt_pin
            or receipt.get('training_authorized') is not False
            or receipt.get('review_required') is not True):
        raise ValueError('Require pinned private YouTube acquisition receipt')
    if (not isinstance(turns,dict) or set(turns)!={'schema','receipt_sha256','wav_sha256','turns'}
            or turns['schema']!=TURNS or turns['receipt_sha256']!=receipt_pin
            or turns['wav_sha256']!=receipt['wav_sha256'] or audio.digest(turns)!=turns_pin
            or not isinstance(turns['turns'],list) or not 1<=len(turns['turns'])<=10000):
        raise ValueError('Require bounded source-clock turn inventory')
    duration_ms=receipt['frames']*1000//receipt['sample_rate']
    previous=None
    results=[]
    for row in turns['turns']:
        if (not isinstance(row,dict) or set(row)!={'cluster','start_ms','end_ms','text'}
                or not isinstance(row['cluster'],str)
                or not re.fullmatch(r'cluster-[a-zA-Z0-9_-]{1,48}',row['cluster'])
                or type(row['start_ms']) is not int or type(row['end_ms']) is not int
                or not 0<=row['start_ms']<row['end_ms']<=duration_ms
                or (previous and previous['end_ms']>row['start_ms'])
                or not isinstance(row['text'],str) or not 1<=len(row['text'])<=2000):
            raise ValueError('Invalid or overlapping anonymous speaker turn')
        value=normal(row['text'])
        question_kind=None
        question=None
        if (previous and previous['cluster']!=row['cluster']
                and row['start_ms']-previous['end_ms']<=5000):
            question_kind=QUESTIONS.get(normal(previous['text']))
            if question_kind:
                question=[previous['start_ms'],previous['end_ms']]
        # A first-person question is not an affirmative self-report.
        claims=[] if row['text'].rstrip().endswith('?') else extract_claims(value,question_kind)
        for kind,place,basis in claims:
            results.append({'cluster':row['cluster'],'claim_kind':kind,'place':place,
                            'basis':basis,'utterance_ms':[row['start_ms'],row['end_ms']],
                            'question_ms':question if basis=='elicited-short-answer' else None,
                            'review_required':True})
        previous=row
    return {'schema':REPORT,'extractor_policy':ORIGIN_POLICY,'receipt_sha256':receipt_pin,'turns_sha256':turns_pin,
            'title_filming_location_lead':title_place(receipt['video']['title']),
            'speaker_origin_leads':results,'speaker_identity_verified':False,
            'accent_verified':False,'training_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('receipt','turns','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--receipt-sha256',required=True)
    p.add_argument('--turns-sha256',required=True)
    a=p.parse_args()
    result=leads(audio.load_json(a.receipt),audio.load_json(a.turns),
                 receipt_pin=a.receipt_sha256,turns_pin=a.turns_sha256)
    if not a.output.is_absolute() or a.output.resolve()!=a.output or a.output.exists():
        raise ValueError('Require new canonical private review file')
    import os
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as stream:
        json.dump(result,stream,ensure_ascii=False,sort_keys=True,indent=2)
        stream.write('\n')
    print(json.dumps({'report_sha256':audio.digest(result),
                      'origin_lead_count':len(result['speaker_origin_leads'])}))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
,'',answer)
            else:
                answer=re.sub(r'^in ','',answer,count=1)
            if question_kind==RESIDENCE:
                answer=re.sub(r' now
            place=INDEX.get(answer)
            if place:
                found=[(question_kind,place,'elicited-short-answer')]
        if not found:
            return []
        out.extend(found)
    return out


def normal(value):
    return ' '.join(unicodedata.normalize('NFKC',value).replace('’',"'").casefold().split()).strip(' .?!,;:')


def title_place(title):
    """Use an explicit prefix only; unknown or ambiguous names stay unresolved."""
    prefix=re.split(r'\s*[:–—]\s*|\s+-\s*|-(?=\s)',title,maxsplit=1)[0]
    return INDEX.get(normal(prefix))


def leads(receipt,turns,*,receipt_pin,turns_pin):
    if (receipt.get('schema')!=audio.RECEIPT or audio.digest(receipt)!=receipt_pin
            or receipt.get('training_authorized') is not False
            or receipt.get('review_required') is not True):
        raise ValueError('Require pinned private YouTube acquisition receipt')
    if (not isinstance(turns,dict) or set(turns)!={'schema','receipt_sha256','wav_sha256','turns'}
            or turns['schema']!=TURNS or turns['receipt_sha256']!=receipt_pin
            or turns['wav_sha256']!=receipt['wav_sha256'] or audio.digest(turns)!=turns_pin
            or not isinstance(turns['turns'],list) or not 1<=len(turns['turns'])<=10000):
        raise ValueError('Require bounded source-clock turn inventory')
    duration_ms=receipt['frames']*1000//receipt['sample_rate']
    previous=None
    results=[]
    for row in turns['turns']:
        if (not isinstance(row,dict) or set(row)!={'cluster','start_ms','end_ms','text'}
                or not isinstance(row['cluster'],str)
                or not re.fullmatch(r'cluster-[a-zA-Z0-9_-]{1,48}',row['cluster'])
                or type(row['start_ms']) is not int or type(row['end_ms']) is not int
                or not 0<=row['start_ms']<row['end_ms']<=duration_ms
                or (previous and previous['end_ms']>row['start_ms'])
                or not isinstance(row['text'],str) or not 1<=len(row['text'])<=2000):
            raise ValueError('Invalid or overlapping anonymous speaker turn')
        value=normal(row['text'])
        question_kind=None
        question=None
        if (previous and previous['cluster']!=row['cluster']
                and row['start_ms']-previous['end_ms']<=5000):
            question_kind=QUESTIONS.get(normal(previous['text']))
            if question_kind:
                question=[previous['start_ms'],previous['end_ms']]
        # A first-person question is not an affirmative self-report.
        claims=[] if row['text'].rstrip().endswith('?') else extract_claims(value,question_kind)
        for kind,place,basis in claims:
            results.append({'cluster':row['cluster'],'claim_kind':kind,'place':place,
                            'basis':basis,'utterance_ms':[row['start_ms'],row['end_ms']],
                            'question_ms':question if basis=='elicited-short-answer' else None,
                            'review_required':True})
        previous=row
    return {'schema':REPORT,'extractor_policy':ORIGIN_POLICY,'receipt_sha256':receipt_pin,'turns_sha256':turns_pin,
            'title_filming_location_lead':title_place(receipt['video']['title']),
            'speaker_origin_leads':results,'speaker_identity_verified':False,
            'accent_verified':False,'training_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('receipt','turns','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--receipt-sha256',required=True)
    p.add_argument('--turns-sha256',required=True)
    a=p.parse_args()
    result=leads(audio.load_json(a.receipt),audio.load_json(a.turns),
                 receipt_pin=a.receipt_sha256,turns_pin=a.turns_sha256)
    if not a.output.is_absolute() or a.output.resolve()!=a.output or a.output.exists():
        raise ValueError('Require new canonical private review file')
    import os
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as stream:
        json.dump(result,stream,ensure_ascii=False,sort_keys=True,indent=2)
        stream.write('\n')
    print(json.dumps({'report_sha256':audio.digest(result),
                      'origin_lead_count':len(result['speaker_origin_leads'])}))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
,'',answer)
            place=INDEX.get(answer)
            if place:
                found=[(question_kind,place,'elicited-short-answer')]
        if not found:
            return []
        out.extend(found)
    return out


def normal(value):
    return ' '.join(unicodedata.normalize('NFKC',value).replace('’',"'").casefold().split()).strip(' .?!,;:')


def title_place(title):
    """Use an explicit prefix only; unknown or ambiguous names stay unresolved."""
    prefix=re.split(r'\s*[:–—]\s*|\s+-\s*|-(?=\s)',title,maxsplit=1)[0]
    return INDEX.get(normal(prefix))


def leads(receipt,turns,*,receipt_pin,turns_pin):
    if (receipt.get('schema')!=audio.RECEIPT or audio.digest(receipt)!=receipt_pin
            or receipt.get('training_authorized') is not False
            or receipt.get('review_required') is not True):
        raise ValueError('Require pinned private YouTube acquisition receipt')
    if (not isinstance(turns,dict) or set(turns)!={'schema','receipt_sha256','wav_sha256','turns'}
            or turns['schema']!=TURNS or turns['receipt_sha256']!=receipt_pin
            or turns['wav_sha256']!=receipt['wav_sha256'] or audio.digest(turns)!=turns_pin
            or not isinstance(turns['turns'],list) or not 1<=len(turns['turns'])<=10000):
        raise ValueError('Require bounded source-clock turn inventory')
    duration_ms=receipt['frames']*1000//receipt['sample_rate']
    previous=None
    results=[]
    for row in turns['turns']:
        if (not isinstance(row,dict) or set(row)!={'cluster','start_ms','end_ms','text'}
                or not isinstance(row['cluster'],str)
                or not re.fullmatch(r'cluster-[a-zA-Z0-9_-]{1,48}',row['cluster'])
                or type(row['start_ms']) is not int or type(row['end_ms']) is not int
                or not 0<=row['start_ms']<row['end_ms']<=duration_ms
                or (previous and previous['end_ms']>row['start_ms'])
                or not isinstance(row['text'],str) or not 1<=len(row['text'])<=2000):
            raise ValueError('Invalid or overlapping anonymous speaker turn')
        value=normal(row['text'])
        question_kind=None
        question=None
        if (previous and previous['cluster']!=row['cluster']
                and row['start_ms']-previous['end_ms']<=5000):
            question_kind=QUESTIONS.get(normal(previous['text']))
            if question_kind:
                question=[previous['start_ms'],previous['end_ms']]
        # A first-person question is not an affirmative self-report.
        claims=[] if row['text'].rstrip().endswith('?') else extract_claims(value,question_kind)
        for kind,place,basis in claims:
            results.append({'cluster':row['cluster'],'claim_kind':kind,'place':place,
                            'basis':basis,'utterance_ms':[row['start_ms'],row['end_ms']],
                            'question_ms':question if basis=='elicited-short-answer' else None,
                            'review_required':True})
        previous=row
    return {'schema':REPORT,'extractor_policy':ORIGIN_POLICY,'receipt_sha256':receipt_pin,'turns_sha256':turns_pin,
            'title_filming_location_lead':title_place(receipt['video']['title']),
            'speaker_origin_leads':results,'speaker_identity_verified':False,
            'accent_verified':False,'training_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('receipt','turns','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--receipt-sha256',required=True)
    p.add_argument('--turns-sha256',required=True)
    a=p.parse_args()
    result=leads(audio.load_json(a.receipt),audio.load_json(a.turns),
                 receipt_pin=a.receipt_sha256,turns_pin=a.turns_sha256)
    if not a.output.is_absolute() or a.output.resolve()!=a.output or a.output.exists():
        raise ValueError('Require new canonical private review file')
    import os
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as stream:
        json.dump(result,stream,ensure_ascii=False,sort_keys=True,indent=2)
        stream.write('\n')
    print(json.dumps({'report_sha256':audio.digest(result),
                      'origin_lead_count':len(result['speaker_origin_leads'])}))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
