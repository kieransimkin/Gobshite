"""Check manuscript citation and evidence integrity, without network access."""
from collections import Counter
from pathlib import Path
import re
import sys

KEY = r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*'
EVIDENCE = r'E-[A-Z][A-Z0-9-]*-[0-9]{3,}'
REFERENCE = re.compile(r'^- \*\*(' + KEY + r')\*\*\s+—\s+(.+)$')
ENTRY = re.compile(r'^\|\s*(' + EVIDENCE + r')\s*\|')
CITATION = re.compile(r'\[(@[^\[\]\n]*)\]')
EVIDENCE_CITE = re.compile(r'\[(E-[^\[\]\n]*)\]')
LEGACY = re.compile(r'\[(' + KEY + r'\d{4}(?:;\s*' + KEY + r'\d{4})*)\](?!\()')


def check(manuscript, references, evidence):
    """Return errors and counts. Uncited ledger entries are legitimate leads."""
    errors = []
    refs = Counter()
    entries = Counter()
    for number, line in enumerate(references.splitlines(), 1):
        if not line.startswith('- **'):
            continue
        match = REFERENCE.fullmatch(line)
        if match is None:
            errors.append(f'references.md:{number}: malformed keyed reference')
            continue
        key, detail = match.groups()
        refs[key] += 1
        if not re.search(r'https?://[^\s)]+', detail):
            errors.append(f'references.md:{number}: {key} has no source URL')
    for number, line in enumerate(evidence.splitlines(), 1):
        if re.match(r'^\|\s*E-', line):
            match = ENTRY.match(line)
            if match is None:
                errors.append(f'evidence.md:{number}: malformed evidence ID')
            else:
                entries[match[1]] += 1
    for kind, counts in (('reference key', refs), ('evidence ID', entries)):
        for key, count in sorted(counts.items()):
            if count > 1:
                errors.append(f'Duplicate {kind}: {key}')
    cited = set()
    linked = set()
    for number, line in enumerate(manuscript.splitlines(), 1):
        location = f'manuscript.md:{number}'
        groups = CITATION.findall(line)
        if line.count('[@') != len(groups):
            errors.append(f'{location}: unclosed citation group')
        for group in groups:
            parts = [item.strip() for item in group.split(';')]
            for part in parts:
                if not re.fullmatch('@' + KEY, part):
                    errors.append(f'{location}: malformed citation {part!r}')
                    continue
                key = part[1:]
                cited.add(key)
                if key not in refs:
                    errors.append(f'{location}: unknown reference key {key}')
        evidence_groups = EVIDENCE_CITE.findall(line)
        if line.count('[E-') != len(evidence_groups):
            errors.append(f'{location}: unclosed evidence ID')
        for group in evidence_groups:
            if not re.fullmatch(EVIDENCE, group):
                errors.append(f'{location}: malformed evidence ID {group!r}')
                continue
            linked.add(group)
            if group not in entries:
                errors.append(f'{location}: unknown evidence ID {group}')
        if LEGACY.search(line):
            errors.append(f'{location}: use explicit [@key; @key] citation syntax')
    for label, counts in (('reference register', refs), ('evidence ledger', entries),
                          ('manuscript citations', cited), ('manuscript evidence links', linked)):
        if not counts:
            errors.append(f'Empty {label}')
    return errors, {'references': len(refs), 'cited': len(cited),
                    'evidence': len(entries), 'linked': len(linked)}


def main(root=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parents[1] / 'docs' / 'paper'
    try:
        files = [(root / name).read_text(encoding='utf-8')
                 for name in ('manuscript.md', 'references.md', 'evidence.md')]
    except (OSError, UnicodeError) as exc:
        print(f'Cannot read paper files: {exc}', file=sys.stderr)
        return 1
    errors, counts = check(*files)
    for error in errors:
        print(error, file=sys.stderr)
    print(f"Paper integrity: {counts['cited']}/{counts['references']} references cited; "
          f"{counts['linked']}/{counts['evidence']} evidence entries linked; {len(errors)} errors")
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
