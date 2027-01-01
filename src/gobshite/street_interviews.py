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
    'Durham','South Shields','Reading','Oxford','Canterbury','Truro',
    'Dunfermline','Dumfries','Greenock','Motherwell','Cumbernauld',
    'Macclesfield','Crewe','Bury','Accrington','Morecambe','Lancaster',
    'Scarborough','Rotherham','Keighley','Redcar','Hartlepool','Darlington',
    'Sutton Coldfield','Dudley','West Bromwich','Telford','Shrewsbury',
    'Loughborough','Corby','Northampton','Kettering',
    'Torquay','Paignton','Taunton','Weston-super-Mare','Gloucester','Cheltenham',
    'Falmouth','Penzance','Newquay','Bournemouth','Poole','Worthing','Bognor Regis',
    'Chichester','Crawley','Maidstone','Rochester','Margate','Ramsgate',
    'Colchester','Chelmsford','Lowestoft','Great Yarmouth','Peterborough',
    'Croydon','Brixton','Hackney','Bethnal Green','Whitechapel',
    'Pontypridd','Merthyr Tydfil','Llanelli','Aberystwyth',
    'Newtownabbey','Lisburn','Armagh','Newry','Omagh','Enniskillen'
)
INDEX={p.casefold():p for p in PLACES}
ORIGIN_POLICY='bounded-conversational-origin-v3'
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
                answer=re.sub(r',? originally$','',answer)
            else:
                answer=re.sub(r'^in ','',answer,count=1)
            if question_kind==RESIDENCE:
                answer=re.sub(r' now$','',answer)
            place=INDEX.get(answer)
            if place:
                found=[(question_kind,place,'elicited-short-answer')]
        if not found:
            return []
        out.extend(found)
    return out


def normal(value):
    return ' '.join(unicodedata.normalize('NFKC',value).replace('’',"'").casefold().split()).strip(' .?!,;:')


# Deliberately narrower than a general named-entity recognizer. A place in
# a football fixture, quoted origin, news topic or travel destination is
# not necessarily the location of a recording.
TITLE_POLICY='bounded-filming-location-v2'
_TITLE_NAMES='|'.join(re.escape(p) for p in sorted(INDEX,key=len,reverse=True))
_TITLE_PLACE=rf'(?P<place>{_TITLE_NAMES})(?![\w\'-])'
_TITLE_CUE=re.compile(
    rf'\b(?:street interviews?|vox pops?|fan interviews?|interviews?|'
    rf'conversations?|walk(?:ing)?|filming|on the streets)'
    rf'\s+(?:in|around|through)\s+{_TITLE_PLACE}')
_TITLE_ASK=re.compile(
    rf'\b(?:asking|interviewing|talking to|speaking to|conversations? with)\s+'
    rf'(?:more\s+)?(?:local\s+)?(?:people|locals|couples|friends|fans|residents|'
    rf'strangers)\s+in\s+{_TITLE_PLACE}')
_TITLE_TAIL=re.compile(r'^(?:[.!?,;:]|\s*[-–—|]|\s+(?:city centre|town centre|'
    r'high street|today|this morning|this evening|about|how|what|why|'
    r'who|when|whether)\b|$)')
_TITLE_AMBIGUOUS=re.compile(r'^\s*(?:and|or|to|vs\.?|versus|near|outside|'
    r'city\s+(?:fc|football club)|united|town\s+fc)\b|^\s*[/&+]')
_TITLE_LIST=re.compile(rf'^\s*[,–—|]\s*(?:{_TITLE_NAMES})(?![\w\'-])')


def title_place(title):
    """Return one explicit filming-location lead, not a speaker label.

    Preserve the old delimited-prefix grammar. Also accept bounded activity
    cues (e.g. "asking friends in Brighton") in a title. Do not guess from a
    standalone embedded place, team name, birthplace or source publisher.
    Conflicting explicit cues or a compound/multi-place location abstain.
    """
    if not isinstance(title,str) or not 1<=len(title)<=500:
        return None
    value=normal(title)
    # Questions and explicitly negative/planned activities
    # are not affirmative filming-location evidence.
    if title.rstrip().endswith('?') or re.search(r'\b(?:no|not|never|will|planning|planned|should|could|would|next)\s+(?:more\s+)?(?:street interviews?|interviews?|vox pops?|conversations?|walking|walk|filming|ask(?:ing)?|interviewing)\b',value):
        return None
    prefix=re.split(r'\s*[:–—|]\s*|\s+-\s*|-(?=\s)',value,maxsplit=1)[0]
    places=set()
    if prefix in INDEX:
        places.add(INDEX[prefix])
    for pattern in (_TITLE_CUE,_TITLE_ASK):
        for match in pattern.finditer(value):
            tail=value[match.end():]
            if _TITLE_AMBIGUOUS.match(tail) or _TITLE_LIST.match(tail):
                return None
            # Require a clear boundary or a bounded continuation rather
            # than interpreting arbitrary following nouns as location.
            if _TITLE_TAIL.match(tail):
                places.add(INDEX[match['place']])
    return next(iter(places)) if len(places)==1 else None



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
    return {'schema':REPORT,'extractor_policy':ORIGIN_POLICY,'title_location_policy':TITLE_POLICY,'receipt_sha256':receipt_pin,'turns_sha256':turns_pin,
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
