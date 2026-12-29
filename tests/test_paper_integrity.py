"""Offline contract tests for journal citation checking."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'check_paper.py'
spec = importlib.util.spec_from_file_location('check_paper', SCRIPT)
paper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(paper)

REFERENCES = '- **first2024** — Example. https://example.invalid/first\n- **second2025** — Lead. https://example.invalid/second\n'
EVIDENCE = '| E-TEXT-001 | Reported | Example | Not reproduced |\n'
MANUSCRIPT = 'Method [@first2024]. Result [E-TEXT-001]. [Read more](references.md).\n'


def test_unused_research_leads_are_allowed():
    errors, counts = paper.check(MANUSCRIPT, REFERENCES, EVIDENCE)
    assert errors == []
    assert counts == {'references': 2, 'cited': 1, 'evidence': 1, 'linked': 1}


def test_grouped_citations():
    errors, counts = paper.check(MANUSCRIPT.replace('[@first2024]', '[@first2024; @second2025]'), REFERENCES, EVIDENCE)
    assert not errors
    assert counts['cited'] == 2


@pytest.mark.parametrize('old,new,expected', [
    ('[@first2024]', '[@absent]', 'unknown reference key absent'),
    ('[@first2024]', '[@first2024; second2025]', 'malformed citation'),
    ('[@first2024]', '[@first2024', 'unclosed citation group'),
    ('[@first2024]', '[first2024]', 'explicit [@key; @key]'),
    ('[E-TEXT-001]', '[E-TEXT-099]', 'unknown evidence ID E-TEXT-099'),
    ('[E-TEXT-001]', '[E-TEXT-x]', 'malformed evidence ID'),
])
def test_invalid_citations(old, new, expected):
    errors, _ = paper.check(MANUSCRIPT.replace(old, new), REFERENCES, EVIDENCE)
    assert any(expected in error for error in errors)


def test_duplicates_and_missing_url():
    errors, _ = paper.check(MANUSCRIPT, REFERENCES + REFERENCES + '- **broken2025** — No URL\n', EVIDENCE + EVIDENCE)
    assert any('Duplicate reference key: first2024' in error for error in errors)
    assert any('Duplicate evidence ID: E-TEXT-001' in error for error in errors)
    assert any('broken2025 has no source URL' in error for error in errors)


def test_cli_missing_file_and_good_fixture(tmp_path, capsys):
    assert paper.main(tmp_path) == 1
    assert 'Cannot read paper files' in capsys.readouterr().err
    for name, content in [('manuscript.md', MANUSCRIPT), ('references.md', REFERENCES), ('evidence.md', EVIDENCE)]:
        (tmp_path / name).write_text(content, encoding='utf-8')
    assert paper.main(tmp_path) == 0
    assert '1/2 references cited' in capsys.readouterr().out
