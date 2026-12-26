"""Conservative lyric diagnostics. Spelling estimates are not phonetic evidence."""
from __future__ import annotations

import json
import re
from pathlib import Path

WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
SECTION = re.compile(r"^\s*(?:\[[^\]\n]+\]|#{1,6}\s+.+)\s*$")


def load_pronunciations(path: Path | None) -> dict:
    if path is None:
        return {}
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise ValueError('Pronunciations must be a JSON object keyed by word')
    result = {}
    for word, info in data.items():
        key = word.casefold().replace('’', "'")
        if (not WORD.fullmatch(key) or key in result or not isinstance(info, dict)
                or set(info) - {'syllables', 'rhyme', 'stress'}):
            raise ValueError('Invalid or duplicate pronunciation entry')
        count = info.get('syllables')
        rhyme, stress = info.get('rhyme'), info.get('stress')
        if (type(count) is not int or not 1 <= count <= 30
                or (rhyme is not None and (not isinstance(rhyme, str) or not rhyme.strip()))
                or (stress is not None and (not isinstance(stress, str) or len(stress) != count or not re.fullmatch('[012]+', stress)))):
            raise ValueError(f'Invalid syllable, rhyme or stress annotation for {word}')
        result[key] = info
    return result


def estimate(word: str) -> int:
    # English spelling heuristic; deliberately not called a pronunciation.
    groups = re.findall(r'[aeiouy]+', word.casefold())
    count = len(groups)
    if count > 1 and word.endswith('e') and not word.endswith(('le', 'ee', 'ye')):
        count -= 1
    return max(1, count)


def line_metrics(line: str, dictionary: dict) -> dict:
    words = [w.casefold().replace('’', "'") for w in WORD.findall(line)]
    known = [dictionary.get(w) for w in words]
    # Digits, abbreviations, punctuation and historical forms may be pronounced
    # differently; never assert meter when the user supplied no pronunciation.
    all_known = bool(words) and all(known) and not any(c.isdigit() for c in line)
    return {'syllables': sum(info['syllables'] if info else estimate(word) for word, info in zip(words, known)),
            'confidence': 'dictionary' if all_known else 'approximate',
            'known_words': sum(info is not None for info in known), 'words': len(words),
            'rhyme': known[-1].get('rhyme') if words and known[-1] and not any(c.isdigit() for c in line) else None,
            'stress': ''.join(info['stress'] for info in known) if all_known and all(info.get('stress') for info in known) else None}


def compare(source: str, output: str, dictionary: dict | None = None) -> dict:
    dictionary = dictionary or {}
    a, b = source.splitlines(), output.splitlines()
    lines, rhyme_pairs, stanza = [], [], []
    layout_matches = [bool(x.strip()) for x in a] == [bool(x.strip()) for x in b]
    sections_match = [(i, x.strip()) for i, x in enumerate(a) if SECTION.match(x)] == [(i, x.strip()) for i, x in enumerate(b) if SECTION.match(x)]
    if layout_matches and sections_match:
        for i, (original, rewritten) in enumerate(zip(a, b), 1):
            if not original.strip() or SECTION.match(original):
                stanza.clear()
                continue
            m, n = line_metrics(original, dictionary), line_metrics(rewritten, dictionary)
            lines.append({'line': i, 'source': m, 'output': n, 'syllable_delta': n['syllables'] - m['syllables'],
                          'stress_match': m['stress'] == n['stress'] if m['stress'] is not None and n['stress'] is not None else None})
            for j, previous, transformed in stanza:
                if previous['rhyme'] is not None and previous['rhyme'] == m['rhyme']:
                    keys = transformed['rhyme'], n['rhyme']
                    rhyme_pairs.append({'lines': [j, i], 'preserved': keys[0] == keys[1] if None not in keys else None})
            stanza.append((i, m, n))
    return {'layout_matches': layout_matches, 'section_labels_match': sections_match, 'lines': lines,
            'known_source_rhyme_pairs': rhyme_pairs, 'certified': False,
            'limitations': 'Approximate spelling counts when annotations are absent; dictionary readings are user-supplied, not verified for the dialect. Unknown rhymes and stresses remain unknown. Perform a spoken or musical review.'}
