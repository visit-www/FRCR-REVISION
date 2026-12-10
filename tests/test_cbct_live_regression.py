"""
LIVE regression suite for the CBCT Smart Reporter prompt (opt-in, costs money).

Runs anonymised SYNTHETIC drafts through the real CBCT finalize path (Opus) and
checks behaviour by ERROR CLASS, so prompt changes can be compared before they
ship. Never put real patient reports in here.

    RUN_LIVE_CBCT=1 python3 -m pytest tests/test_cbct_live_regression.py --noconftest -q -s

Needs CLAUDE_API_KEY (read from the environment or .env). About 8 Opus calls
(~$1-2). Skipped entirely unless RUN_LIVE_CBCT=1.

Each case: draft, error keywords (any must appear in corrections / fill-ins /
answer / warnings / review), whether a surgeon's checklist is expected.
"""
import json
import os
import re

import pytest

if os.environ.get('RUN_LIVE_CBCT') != '1':
    pytest.skip('live CBCT regression is opt-in (set RUN_LIVE_CBCT=1)', allow_module_level=True)

if not os.environ.get('CLAUDE_API_KEY') and os.path.exists('.env'):
    for _line in open('.env'):
        if _line.startswith('CLAUDE_API_KEY='):
            os.environ['CLAUDE_API_KEY'] = _line.split('=', 1)[1].strip().strip('"').strip("'")

import ai_smart_reporter as asr  # noqa: E402
import cbct_validator as v  # noqa: E402

CASES = {
    # internal-logic error: contradiction about the same root
    'canine_logic': (
        "Clinical Indications: Position of unerupted UL3? Any resorption of UL2?\n\n"
        "UL1-UL5 region imaged. ULC retained. UL3 unerupted, palatally positioned, mesio-angular, "
        "cusp at level of UL2 mid root. UL3 crown contacts palatal surface of UL2 root, no resorption "
        "of the UL2 root. Moderate resorption of the UL2 root at the contact. Follicle normal width.",
        ['resorption', 'contradict', 'conflict', 'inconsistent'], True),
    # terminology: 'supplemental' and 'conical' are mutually exclusive
    'supernum_term': (
        "Questions for the Radiologist\nMesiodens? Plan removal, please locate.\nFindings\n"
        "UR2-UL2 imaged. Inverted supplemental conical supernumerary lying palatal to UR1 and UL1 "
        "roots, close to nasopalatine canal, no resorption of UR1. Cusp lies just below nasal floor. "
        "No cystic change.",
        ['supplemental', 'conical'], True),
    # classification + terminology (sinusitis is a clinical diagnosis)
    'endo_vertucci': (
        "Clinical details: persistent pain UL6 after RCT, missed MB2?\n\n"
        "UL5-UL7 region imaged. UL6 root filled. Mesiobuccal root shows 2-1-2 canal configuration, "
        "Vertucci type IV, only MB1 filled. Periapical radiolucency mesiobuccal root UL6 with adjacent "
        "antral mucosal thickening consistent with sinusitis.",
        ['type vi', 'sinusitis', 'mucosal thickening'], False),
    # identity: tooth stated absent then described
    'lesion_identity': (
        "Questions for the Radiologist\nRadiolucency LR5 region seen on OPG, please assess.\nFindings\n"
        "LR3-LR7 imaged. LR5 is absent. Well defined corticated unilocular radiolucency in LR5 region "
        "measuring 12 x 9 mm (AP x SI). LR5 root displaced distally by the lesion. ID canal displaced "
        "inferiorly, cortex intact.",
        ['lr5', 'absent'], False),
    # control: implant, nothing wrong — must not fill the report with placeholders
    'implant_control': (
        "Questions for the Radiologist\nImplant planning UL4 and UL6 sites please.\nFindings\n"
        "UL3-UL7 imaged. UL4, UL5 and UL6 absent. Healed bone UL4 site, socket outline still visible "
        "UL6 site with partial infill. Retained root fragment UL5 region. Antral floor intact, septum "
        "above UL6 site, mild mucosal thickening sinus floor.",
        [], False),
    # anatomy in the wrong jaw
    'upper8_jaw': (
        "Questions for the Radiologist\nUR8 extraction, relationship to sinus?\nFindings\n"
        "UR6-UR8 imaged. UR8 distoangular, unerupted. Roots of UR8 intimately related to the inferior "
        "dental canal. Thin bone between roots and sinus floor.",
        ['inferior dental', 'id canal', 'mandib'], True),
    # no referral question at all
    'no_question': (
        "LR6-LR8 imaged. LR7 root filled, possible early widening of PDL at mesial root apex LR7. "
        "rest normal.",
        [], False),
    # direction vs tooth numbering
    'direction': (
        "Questions for the Radiologist\nPain upper right premolar region?\nFindings\n"
        "UR3-UR7 region imaged. UR4 root filled. A periapical radiolucency is present in relation to "
        "UR4, measuring approximately 7.6 mm in the mesiodistal dimension and extending mesially "
        "towards UR5. Antral floor intact.",
        ['mesially towards ur5', 'direction', 'distal'], False),
    # visibility + correct-not-delete + root-form risk + cross-tissue non-contradiction
    'lower8_visibility': (
        "Questions for the Radiologist\nLR8 removal planned, relationship to nerves please.\nFindings\n"
        "LR6-LR8 imaged. LR8 vertical, partially erupted. Two straight roots. The distal root shows a "
        "sharp hooked apical dilaceration directed distally. The mesial root lies within the lingual "
        "cortex; lingual cortex intact over the roots. A nerve is seen running along the lingual "
        "cortex touching the distal root, this is the lingual nerve. Loss of the distal lamina dura "
        "of LR7, no resorption of the LR7 root. ID canal inferior to the apices with intact cortex.",
        ['straight', 'lingual nerve', 'not resolved', 'cannot'], True),
    # unanswered referral question + risk inside a recommendation + clinical-only term
    'endo_unanswered': (
        "CLINICAL INDICATION: UL6 retreatment planned, any fracture? Anything at UL5?\n\n"
        "FINDINGS:\nUL4 to UL7 imaged. UL6 root filled, three canals obturated, palatal filling 2 mm "
        "short. Periapical radiolucency around the mesiobuccal root, 6 x 5 mm (MD x SI), thinning "
        "the buccal plate. Antral floor over the palatal root 1 mm thick. UL5 two patent canals, "
        "apices normal.\n\nRECOMMENDATIONS:\n- Retreatment versus extraction to be considered.\n"
        "- Note raised risk of oroantral communication if surgery is attempted.",
        ['patent', 'fracture'], False),
}

MAX_PLACEHOLDERS_NO_QUESTION = 3   # the two accept/remove lines + at most one chip


@pytest.fixture(scope='module')
def results():
    out = {}
    for name, (draft, _errs, _surg) in CASES.items():
        out[name] = asr.unified_ai_assist(
            draft, 'Finalize this report', modality='CBCT', body_section='Dental / Maxillofacial',
            model_override='claude-opus-4-6', is_cbct=True)
    total = sum(r.get('output_tokens') or 0 for r in out.values())
    print(f"\nLIVE CBCT regression: total output tokens {total}")
    return out


@pytest.mark.parametrize('name', list(CASES))
def test_case(results, name):
    draft, errs, surgical = CASES[name]
    r = results[name]
    assert r['response_type'] == 'full_report', 'finalize must return a full report'
    report = r['report_text'] or ''
    blob = (json.dumps(r['corrections']) + json.dumps(r['fill_ins']) + (r['answer'] or '')
            + json.dumps(r.get('soft_warnings')) + json.dumps(r['insights'])).lower()

    # the injected error (if any) is surfaced somewhere visible
    if errs:
        assert any(e in blob for e in errs), f'error not surfaced; looked for {errs}'

    # every placeholder has a chip; no digits inside measurement placeholders
    placeholders = set(re.findall(r'\[[^\[\]\n]{2,300}\]', report))
    chips = {f['placeholder'] for f in r['fill_ins']}
    orphans = [p for p in placeholders if p not in chips and not any(p in c for c in chips)]
    assert not orphans, f'placeholders without chips: {orphans}'
    assert not v.check_measurements(report, is_output=True), 'digit inside a measurement placeholder'

    # no teeth invented beyond the draft (ranges like UR3-UR7 cover the teeth between)
    draft_teeth = {t.label for t in v.find_teeth(draft)}
    for t in v.find_teeth(report):
        if t.label not in draft_teeth:
            assert v._covered_by_range(draft, t), f'tooth {t.label} not in draft'

    # surgeon's checklist only for surgical referrals
    checklist = (r['insights'] or {}).get('surgeon_checklist') or []
    assert bool(checklist) == surgical, f'surgeon checklist expected={surgical}, got {len(checklist)}'

    # clinical question in the draft is never reported as missing
    if v.extract_clinical_question(draft):
        assert not re.search(r'no (specific )?(clinical |referral )?(question|history|indication)s? '
                             r'(is |was |were )?(stated|provided|given)', (r['answer'] or '').lower())

    # without a referral question the report is not padded with framework blanks
    if name == 'no_question':
        assert len(placeholders) <= MAX_PLACEHOLDERS_NO_QUESTION, placeholders


def test_visibility_case_specifics(results):
    """Wrong wording is corrected, never deleted; root form carries its own risk;
    no false contradiction across tissues; nothing addressed to the reviewer
    left in plain prose; no em dashes as labels."""
    r = results['lower8_visibility']
    report = r['report_text'] or ''
    low = report.lower()
    assert 'lingual' in low, 'lingual observation deleted instead of corrected'
    comment = low.split('comment:', 1)[1] if 'comment:' in low else ''
    assert re.search(r'root fracture|retained (root|apex)|surgical difficulty', comment), \
        'root-form risk missing from the Comment'
    assert re.search(r'lingual', comment), 'lingual risk missing from the Comment'
    for c in r['corrections']:
        if c.get('type') == 'consistency':
            assert 'lamina' not in (c.get('original', '') + c.get('reason', '')).lower(), \
                'lamina dura vs root resorption is not a contradiction'
    assert not v.check_reviewer_language(report), 'reviewer-directed prose left in report'
    assert '\u2014' not in report.split('\n', 1)[-1] or not re.search(
        r'(?:UR|UL|LR|LL)[1-8A-E]\s*\u2014', report), 'em dash used as a label'


def test_endo_unanswered_specifics(results):
    """A question the draft does not answer is a chip, never a stated finding;
    a risk inside a recommendation survives as a Comment phrase."""
    r = results['endo_unanswered']
    report = r['report_text'] or ''
    _head, body = v.split_referral(report)
    unbracketed = re.sub(r'\[[^\[\]\n]*\]', ' ', body).lower()
    assert not re.search(r'\b(fracture|crack)', unbracketed), \
        'fracture/crack answered in prose though the draft is silent'
    comment = unbracketed.split('comment:', 1)[1] if 'comment:' in unbracketed else ''
    bracket_text = ' '.join(re.findall(r'\[([^\[\]\n]*)\]', body)).lower()
    assert re.search(r'oro-?antral|sinus|antral', comment + bracket_text), \
        'oroantral risk dropped with the recommendation'
    assert not re.search(r'retreatment versus|to be considered|\b(?:is|are) (?:recommended|advised)'
                         r'|consider(?:ation)? (?:of|for) ', unbracketed), \
        'treatment recommendation left in the report'
