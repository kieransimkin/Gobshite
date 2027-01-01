"""Versioned publisher-linked recording attribution leads.

These are manually researched catalogue-section labels, not general verified
voice labels, and never authorize acquisition or training. Keep v1 immutable
for offline replay; additional evidence belongs in a later registry version.
"""
from . import licensed_speech_pending as cv
from . import licensed_speech_priority as coverage

SCHEMA='gobshite.librivox-narrator-attribution.v1'
REGISTRY='celebration-accent-projects-v1'
VOL1='https://librivox.org/celebration-of-dialects-and-accents-vol-1/'
VOL2='https://librivox.org/celebration-of-dialects-and-accents-vol-2-by-aesop/'
# Publisher section ordinal (not API section ID), precise catalogue link,
# normalized paraphrase of recording label and conservative regional bucket.
EVIDENCE=(
    ('4218',VOL1,11,'Black Country, softened','west-midlands'),
    ('1790',VOL1,31,'Northern Irish','northern-ireland'),
    ('2588',VOL1,2,'Irish (unspecified region)',None),
    ('3470',VOL2,8,'Lancashire','north-west'),
    ('8691',VOL2,20,'Midlands (unspecified region)',None),
)


def report(exploration,*,gaps=None,coverage_sha256=None,coverage_status='not-configured'):
    """Rank researched IDs, and match only exact catalogue reader IDs.

    Include researched leads not yet present in the current scan so a high
    project-count cutoff cannot hide known scarce-region leads. Do not
    transfer a section's accent label onto any other recording.
    """
    from . import librivox_narrator_exploration as novel
    from . import librivox_reader_discovery as discovery
    if exploration.get('schema')!=novel.SCHEMA or exploration.get('training_authorized') is not False:
        raise ValueError('Invalid narrator exploration')
    rows=exploration['candidates']
    observed={r['reader_id']:r for r in rows}
    if len(observed)!=len(rows):
        raise ValueError('Duplicate exploration reader')
    regions={r[4] for r in EVIDENCE if r[4] is not None}
    scoped_gaps={region:(gaps or {}).get(region,0) for region in sorted(regions)}
    weights=coverage.weights(regions,scoped_gaps)
    leads=[]
    for reader,url,ordinal,label,region in EVIDENCE:
        if reader in discovery.READERS:
            raise ValueError('Novel evidence overlaps frozen reader register')
        candidate=observed.get(reader)
        leads.append({'reader_id':reader,'reader_catalogue':discovery.reader_url(reader),
            'evidence_url':url,'section_ordinal':ordinal,'recording_label':label,
            'regional_lead':region,'regional_weight':weights.get(region,1),
            'attribution_status':'publisher-recording-label',
            'observed_in_shortlist':candidate is not None,
            'projects_observed':candidate['projects_observed'] if candidate else None,
            'example':candidate['example'] if candidate else None,
            'accent_confirmed':False,'original_verified':False,'training_eligible':False})
    leads.sort(key=lambda r:(r['regional_lead'] is None,-r['regional_weight'],
                             not r['observed_in_shortlist'],-(r['projects_observed'] or 0),
                             int(r['reader_id'])))
    return {'schema':SCHEMA,'registry':REGISTRY,'registry_sha256':cv.row_hash(EVIDENCE),
            'scan_sha256':exploration['scan_sha256'],'exploration_sha256':cv.row_hash(exploration),
            'coverage_sha256':coverage_sha256,'coverage_status':coverage_status,
            'regional_weights':weights,'regional_gaps':scoped_gaps,'leads':leads,
            'matched_shortlist_ids':sum(r['observed_in_shortlist'] for r in leads),
            'unmatched_shortlist_ids':len(rows)-sum(r['observed_in_shortlist'] for r in leads),
            'audio_downloaded':False,'training_authorized':False}
