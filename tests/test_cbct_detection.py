"""CBCT context detection used by assist, proofread, walkthrough and dictation.
Run: python3 -m pytest tests/test_cbct_detection.py --noconftest -q
"""
import pytest

asr = pytest.importorskip('ai_smart_reporter')


@pytest.mark.parametrize('mod,bs,flag,expected', [
    ('CBCT', '', False, True),
    ('Cone beam CT', '', False, True),
    ('', 'Dental / Maxillofacial', False, True),
    ('CT', 'Incidental findings', False, False),   # 'inci-dental' must not match
    ('CT', 'Accidental injury', False, False),
    ('CT', 'Maxillofacial trauma', False, False),  # facial CT is not dental CBCT
    ('CT', 'Chest', True, True),                   # explicit checkbox wins
])
def test_is_cbct_context(mod, bs, flag, expected):
    assert asr.is_cbct_context(mod, bs, flag) is expected


def test_proofread_addendum_protects_house_style():
    t = asr.CBCT_PROOFREAD_ADDENDUM
    for needle in ('UR/UL/LR/LL', 'No further finding of note', 'never change them'):
        assert needle in t
