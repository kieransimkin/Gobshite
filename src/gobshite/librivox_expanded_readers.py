"""Frozen, additional voluntary self-description leads (not clip labels).

Source: LibriVox Wiki Accents Table, revision 33187 as identified by the
live page on 2027-01-01; linked catalogue IDs individually checked.
Do not infer accent from residence, ability to perform voices, or names.
"""
from . import licensed_speech_pending as cv

REGISTRY='additional-self-described-readers-v1'
EVIDENCE='https://wiki.librivox.org/index.php?title=Accents_Table&oldid=33187'
# ID, normalized self-description, conservative regional bucket.
ROWS=(
    ('2198','South-East English (Guildford self-description)','south-east'),
    ('2623','Welsh tonality and resonance','wales'),
    ('296','Slight Northern English and Welsh influence (mixed)',None),
    ('12075','Generic Southern English (broad)',None),
)
READERS={ident:label for ident,label,_ in ROWS}
REGIONS={ident:region for ident,_,region in ROWS if region is not None}


def digest():
    return cv.row_hash({'registry':REGISTRY,'source':EVIDENCE,'rows':ROWS})


def valid_source(row):
    ident=row.get('reader_id')
    return (ident in READERS and row.get('accent_lead')==READERS[ident]
            and row.get('accent_evidence')==EVIDENCE
            and row.get('reader_catalogue')=='https://librivox.org/reader/'+ident)
