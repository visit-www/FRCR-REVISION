"""Unit tests for the CBCT Gemini second reader (parsing + prompt building).
Run: python3 -m pytest tests/test_cbct_second_read.py --noconftest -q
"""
import json
import cbct_second_read as sr


def test_parse_flags_sorted_and_capped():
    raw = json.dumps({'flags': [
        {'class': 'logic', 'severity': 'medium', 'statement': 'a', 'issue': 'm1'},
        {'class': 'faithfulness', 'severity': 'high', 'statement': 'b', 'issue': 'h1'},
    ] + [{'class': 'x', 'severity': 'medium', 'issue': f'i{n}'} for n in range(10)]})
    flags = sr._parse_flags(raw)
    assert len(flags) == sr.MAX_FLAGS
    assert flags[0]['severity'] == 'high' and flags[0]['issue'] == 'h1'


def test_parse_flags_tolerates_fences_and_junk():
    assert sr._parse_flags('```json\n{"flags": []}\n```') == []
    assert sr._parse_flags('not json') == []
    assert sr._parse_flags('{"flags": [{"class": "x"}]}') == []  # no issue -> dropped


def test_user_prompt_contains_draft_report_and_hints():
    p = sr.build_user_prompt('DRAFT TEXT', 'REPORT TEXT', 'CQ?', 'ANS',
                             [{'original': 'o'}], [{'placeholder': '[x]', 'hint': 'HINT'}],
                             {'teaching_point': 'TP'})
    for needle in ('DRAFT TEXT', 'REPORT TEXT', 'CQ?', 'ANS', 'HINT', 'TP'):
        assert needle in p


def test_no_key_returns_unavailable(monkeypatch):
    monkeypatch.setattr(sr, '_get_gemini_key', lambda: '')
    r = sr.second_read('d', 'r')
    assert r['status'] == 'unavailable' and r['flags'] == []
