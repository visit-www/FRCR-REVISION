"""Unit tests for cbct_repair.apply_patches (no API calls).

    python3 -m pytest tests/test_cbct_repair.py --noconftest -q
"""
import cbct_repair as r

REPORT = ('UL6: The UL6 is root filled. Comment: There is a periapical radiolucency. '
          'No fracture line is identified.')


def test_replace_becomes_chip():
    p = [{'flag': 0, 'action': 'replace', 'find': 'No fracture line is identified.',
          'text': '[No fracture line is identified / A fracture line is identified]',
          'placeholder': '[No fracture line is identified / A fracture line is identified]',
          'options': ['No fracture line is identified.', 'A fracture line is identified.'],
          'hint': 'Scroll axial slices.'}]
    text, fills, res = r.apply_patches(REPORT, p)
    assert '[No fracture line is identified / A fracture line is identified]' in text
    assert 'No fracture line is identified.' not in text.replace('[No fracture', '')
    assert fills[0]['type'] == 'options' and res[0]['status'] == 'applied'


def test_insert_after_adds_line():
    p = [{'flag': 1, 'action': 'insert_after', 'find': 'There is a periapical radiolucency.',
          'text': ' [Features associated with an increased risk of oroantral communication.]',
          'placeholder': '[Features associated with an increased risk of oroantral communication.]',
          'options': ['Features associated with an increased risk of oroantral communication.']}]
    text, fills, res = r.apply_patches(REPORT, p)
    assert 'radiolucency. [Features associated' in text and res[0]['status'] == 'applied'


def test_stale_or_malformed_patch_not_applied():
    stale = [{'flag': 0, 'action': 'replace', 'find': 'text the trainee already edited away',
              'text': '[x]', 'placeholder': '[x]', 'options': ['x']}]
    two_brackets = [{'flag': 0, 'action': 'replace', 'find': 'No fracture line is identified.',
                     'text': '[a] and [b]', 'placeholder': '[a]', 'options': ['a']}]
    for p in (stale, two_brackets):
        text, fills, res = r.apply_patches(REPORT, p)
        assert text == REPORT and not fills and res[0]['status'] == 'not_applied'


def test_skip_is_reported_not_applied():
    text, fills, res = r.apply_patches(REPORT, [{'flag': 2, 'action': 'skip', 'reason': 'faithful'}])
    assert text == REPORT and res[0] == {'flag': 2, 'status': 'skipped', 'reason': 'faithful'}
