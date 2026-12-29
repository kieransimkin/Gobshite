"""Compile documented lexical leads into provisional collection targets, offline."""
from __future__ import annotations

import argparse
import json
from importlib.resources import files
from pathlib import Path

from . import synthesis_qualification as q
from .synthesis_linguistic_coverage import targets
from .synthesis_shared import normalize_word, load_lexicon

SCHEMA = 'gobshite.synthesis-target-inventory.v1'


def compile_inventory(packs, profiles, regions, *, min_clips=5, phone_lexicon=None, phone_words=None, pitch=False):
    """Packs must have passed lexicon.validate_pack. No evidence of dialect identity."""
    region_map = {k: v['region'].lower().replace(' ', '-') for k,v in profiles.items()
                  if v['kind'] == 'regional-target'}
    regions = sorted(set(regions))
    if not regions or not set(regions) <= set(region_map.values()):
        raise ValueError('Choose canonical regional target names')
    if type(min_clips) is not int or not 1 <= min_clips <= 100:
        raise ValueError('Invalid target clip count')
    result = {r:{} for r in regions}
    evidence = {r:{} for r in regions}

    def add(region, kind, tokens, provenance):
        key = kind+'-'+q.digest({'kind':kind,'tokens':tokens})[:24]
        target = {'kind':kind,'tokens':tokens,'min_clips':min_clips}
        if key in result[region] and result[region][key] != target:
            raise ValueError('Target ID collision')
        result[region][key] = target
        rows = evidence[region].setdefault(key, [])
        if provenance not in rows:
            rows.append(provenance)

    pins = []
    for pack in packs:
        pin = q.digest(pack)
        pins.append(pin)
        for entry in pack['entries']:
            if (entry['status'] not in ('attested','referenced') or 'contemporary' not in entry['eras']
                    or not entry.get('sources') or not entry.get('observations')):
                continue
            # Include only explicitly regional profiles, never creative or general British.
            local = sorted({region_map[d] for d in entry['dialects'] if d in region_map} & set(regions))
            for expression in [entry['expression'], *entry.get('variants', [])]:
                tokens = [normalize_word(t) for t in expression.split()]
                if (not 1 <= len(tokens) <= 8 or any(not t or len(t)>64 or not any(c.isalpha() for c in t)
                        or any(ord(c)<32 for c in t) for t in tokens)):
                    continue
                for region in local:
                    add(region,'phrase',tokens,{'pack_sha256':pin,'entry_sha256':q.digest(entry),
                        'status':entry['status'],'dialects':sorted(d for d in entry['dialects'] if region_map.get(d)==region),
                        'observations':entry['observations'],
                        'sources':{s:pack['sources'][s] for s in sorted(set(entry['sources']))}})
    phone_pin = None
    if phone_words and phone_lexicon is None:
        raise ValueError('Phone word selection requires a pinned local lexicon')
    if phone_lexicon is not None:
        dictionary, phone_pin = load_lexicon(phone_lexicon)
        # The shared loader validates schema. Re-read and hash to detect changes.
        import hashlib
        raw = Path(phone_lexicon).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=phone_pin:
            raise ValueError('Phone lexicon changed')
        data = json.loads(raw)
        selected = sorted(set(phone_words or dictionary))
        if not set(selected) <= dictionary.keys():
            raise ValueError('Unknown phone lexicon word')
        for word in selected:
            entry = data['words'][word]
            for variant in dictionary[word]:
                if len(variant)>8:
                    raise ValueError('Phone sequence exceeds target limit; choose shorter words')
                for region in regions:
                    add(region,'phones',list(variant),{'lexicon_sha256':phone_pin,'reference_word':word,
                        'lexical_set':entry['lexical_set'],'sources':{s:data['sources'][s] for s in entry['sources']},
                        'regional_assignment':'cross-regional-comparison','word_identity_verified':False})
    if pitch:
        for region in regions:
            for kind in ('pitch-rise','pitch-fall'):
                add(region,kind,[],{'basis':'generic-acoustic-diversity','regional_assignment':'none'})
    missing = [r for r in regions if not any(t['kind']=='phrase' for t in result[r].values())]
    result = {r:dict(sorted(v.items())) for r,v in result.items() if v}
    # Never silently prune a pronunciation contrast or a region's lexical targets.
    if result:
        targets(result, regions)
    return {'schema':SCHEMA,'lexicon_pack_sha256':sorted(pins),'phone_lexicon_sha256':phone_pin,
            'profiles_sha256':q.digest(profiles),'linguistic_targets':result,
            'evidence':{r:{k:sorted(v,key=q.digest) for k,v in sorted(evidence[r].items())} for r in result},
            'regions_without_lexical_evidence':missing,'hypotheses_only':True,'training_authorized':False}


def main(argv=None):
    from .lexicon import bundled_pack, validate_pack
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--region', action='append', required=True)
    parser.add_argument('--pack', type=Path, help='Additional independently curated version-1 lexical pack')
    parser.add_argument('--phone-lexicon', type=Path)
    parser.add_argument('--phone-word', action='append')
    parser.add_argument('--pitch', action='store_true')
    parser.add_argument('--min-clips', type=int, default=5)
    parser.add_argument('--targets-only', action='store_true')
    args = parser.parse_args(argv)
    data = files('gobshite.data')
    packs = [bundled_pack(), json.loads(data.joinpath('synthesis-lexical-leads.json').read_text(encoding='utf-8'))]
    if args.pack:
        with args.pack.open('rb') as stream:
            raw = stream.read(4*1024**2+1)
        if len(raw)>4*1024**2:
            parser.error('Additional pack exceeds 4 MiB')
        packs.append(json.loads(raw))
    try:
        for pack in packs:
            validate_pack(pack)
        profiles = json.loads(data.joinpath('dialects.json').read_text(encoding='utf-8'))
        report = compile_inventory(packs,profiles,args.region,min_clips=args.min_clips,
                                   phone_lexicon=args.phone_lexicon,phone_words=args.phone_word,pitch=args.pitch)
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report['linguistic_targets'] if args.targets_only else report,ensure_ascii=True,sort_keys=True,indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
