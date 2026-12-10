"""Tests for per-case framework selection (cbct_frameworks).
Run: python3 -m pytest tests/test_cbct_frameworks.py --noconftest -q
"""
from cbct_frameworks import select_frameworks, framework_section, FRAMEWORKS


def test_third_molar_removal_gets_surgical():
    k = select_frameworks('LL8 position for surgical removal, relation to IDC?', 'LL8 mesioangular')
    assert 'third_molar' in k and 'surgical' in k


def test_impacted_canine():
    k = select_frameworks('Position of upper canines? resorption of incisors?', 'UR3 unerupted, palatal')
    assert 'canine' in k and 'surgical' in k


def test_supernumerary():
    assert 'supernumerary' in select_frameworks('?mesiodens for removal', '')


def test_endo_question_not_surgical():
    k = select_frameworks('?missed canal LL6 persistent pain post RCT', 'LL6 root filled')
    assert k == ['endodontic']
    assert 'leave insights.surgeon_checklist empty' in framework_section(
        '?missed canal LL6 persistent pain post RCT', 'LL6 root filled')


def test_implant_case():
    assert select_frameworks('Pre implant assessment LL4 site', '')[0] == 'implant'


def test_lesion_case():
    assert 'lesion' in select_frameworks('dense bony island below LR6, monitor?', '')


def test_routine_draft_words_do_not_add_frameworks_when_question_given():
    # 'apical' and 'antral' in a normal sentence must not pull in endo/sinus frameworks
    k = select_frameworks('Pre implant analysis LL4', 'No apical pathology. Antral floor intact.')
    assert k == ['implant']


def test_no_question_draft_drives_selection():
    assert 'endodontic' in select_frameworks('', 'UL6 root filled, periapical radiolucency')


def test_unknown_case_has_none_note():
    assert 'none recognised' in framework_section('please report', 'scan reviewed')


def test_max_four():
    k = select_frameworks('implant, extraction of UR8, sinus, cyst, endo retreat, canine, mesiodens', '')
    assert len(k) <= 4


def test_frameworks_have_no_worked_tooth_examples():
    import re
    for name, text in FRAMEWORKS.items():
        assert not re.search(r'\b(UR|UL|LR|LL)\s?[1-8A-E]\b', text), name
