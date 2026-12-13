"""
Deterministic CBCT report validator — the rule-checkable half of the
CBCT "error-detection net".

Design principle: catch CLASSES of error from a generic model of the
dentition, never per-error patches. Everything here is derived from:
  * a dental coordinate model (jaw, side, position along the arch,
    permanent 1-8 / deciduous A-E, midline), and
  * small closed reference tables (structure -> jaw, classification
    systems).
So any tooth-to-tooth direction claim, any structure placed in the wrong
jaw, any quadrant/side mismatch with the clinical question, any tooth
called absent and then described, and any classification label that
contradicts its own pattern is checked — not just the examples that
prompted the rule.

The validator NEVER guesses which reading the trainee meant. When a
statement is internally impossible it (a) raises a visible soft warning
and (b) where the phrase survives in the final report, turns it into an
options fill-in offering each plausible correction plus the original
wording, so the trainee decides.

Pure Python, no app imports — unit-testable in isolation.
"""
import re

# ---------------------------------------------------------------------------
# Dental coordinate model
# ---------------------------------------------------------------------------

_DECIDUOUS_POS = {'A': 1, 'B': 2, 'C': 3, 'D': 4, 'E': 5}
_POS_DECIDUOUS = {v: k for k, v in _DECIDUOUS_POS.items()}

# UR4, UR 4, LLE (deciduous letters only without a space, to avoid prose).
_TOOTH_RE = re.compile(r'\b(UR|UL|LR|LL)(?:\s?([1-8])|([A-E]))\b', re.IGNORECASE)


class Tooth:
    __slots__ = ('quad', 'pos', 'deciduous', 'start', 'end', 'text')

    def __init__(self, quad, pos, deciduous, start=-1, end=-1, text=''):
        self.quad = quad.upper()
        self.pos = pos
        self.deciduous = deciduous
        self.start = start
        self.end = end
        self.text = text

    @property
    def jaw(self):
        return 'upper' if self.quad[0] == 'U' else 'lower'

    @property
    def side(self):
        return 'right' if self.quad[1] == 'R' else 'left'

    @property
    def label(self):
        return self.quad + (_POS_DECIDUOUS[self.pos] if self.deciduous else str(self.pos))

    def key(self):
        return (self.quad, self.pos, self.deciduous)


def find_teeth(text):
    out = []
    for m in _TOOTH_RE.finditer(text or ''):
        quad = m.group(1)
        if m.group(2):
            out.append(Tooth(quad, int(m.group(2)), False, m.start(), m.end(), m.group(0)))
        else:
            out.append(Tooth(quad, _DECIDUOUS_POS[m.group(3).upper()], True,
                             m.start(), m.end(), m.group(0)))
    return out


def relation(a, b):
    """Where does tooth B lie relative to tooth A along the arch?

    Returns 'mesial', 'distal', 'same', or 'cross-jaw'.
    Mesial = towards the midline, continuing across it.
    """
    if a.jaw != b.jaw:
        return 'cross-jaw'
    if a.side != b.side:
        return 'mesial'
    if b.pos < a.pos:
        return 'mesial'
    if b.pos > a.pos:
        return 'distal'
    return 'same'


def neighbour(a, direction):
    """Adjacent tooth of the same dentition in the given direction, or None."""
    max_pos = 5 if a.deciduous else 8
    if direction == 'mesial':
        if a.pos > 1:
            return Tooth(a.quad, a.pos - 1, a.deciduous)
        other = a.quad[0] + ('L' if a.side == 'right' else 'R')
        return Tooth(other, 1, a.deciduous)
    if a.pos < max_pos:
        return Tooth(a.quad, a.pos + 1, a.deciduous)
    return None


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

def split_sentences(text):
    parts = re.split(r'(?<=[.!?;])\s+(?=[A-Z\[(])|\n+', text or '')
    return [p.strip() for p in parts if p and p.strip()]


_DIR_WORD = r'(mesial|distal|anterior|posterior)(ly)?'
_SWAP = {'mesial': 'distal', 'distal': 'mesial', 'anterior': 'posterior', 'posterior': 'anterior'}
_CANON = {'mesial': 'mesial', 'distal': 'distal', 'anterior': 'mesial', 'posterior': 'distal'}

_TOOTH_PAT = r'(?:UR|UL|LR|LL)(?:\s?[1-8]|[A-E])\b'

# "<from A> ... mesially towards B"  => claim: B lies <dir> of A
_TOWARDS_RE = re.compile(
    r'\b' + _DIR_WORD + r'\b(?:[^.;]{0,25}?)\b(?:towards?|into|reaching|to reach|as far as|up to|extending to)\s+'
    r'(?:the\s+)?(?:region\s+of\s+(?:the\s+)?)?(' + _TOOTH_PAT + ')',
    re.IGNORECASE)
# "A lies mesial to B" => claim: A lies <dir> of B
_RELATIVE_RE = re.compile(
    r'\b' + _DIR_WORD + r'\s+(?:to|of)\s+(?:the\s+)?(' + _TOOTH_PAT + ')',
    re.IGNORECASE)

# Clause breakers between subject tooth and a relational direction word.
_CLAUSE_BREAK = re.compile(r'[,;:]|\b(?:and|but|while|whereas|which|whilst)\b', re.IGNORECASE)


def _match_case(word, template):
    if template.isupper():
        return word.upper()
    if template[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


def _swap_dir_in_span(span, dir_word):
    swapped = _SWAP[dir_word.lower()]
    return re.sub(r'\b' + dir_word + r'(?=ly\b|\b)', _match_case(swapped, dir_word), span, count=1)


def _replace_tooth_in_span(span, old_tooth_text, new_label):
    idx = span.rfind(old_tooth_text)
    if idx < 0:
        return None
    return span[:idx] + new_label + span[idx + len(old_tooth_text):]


# ---------------------------------------------------------------------------
# Check 1 — spatial direction vs tooth numbering
# ---------------------------------------------------------------------------

def check_directions(text):
    """Return a list of direction issues found in text."""
    issues = []
    for sent in split_sentences(text):
        teeth = find_teeth(sent)
        if len(teeth) < 2:
            continue
        for regex, kind in ((_TOWARDS_RE, 'towards'), (_RELATIVE_RE, 'relative')):
            for m in regex.finditer(sent):
                dir_word = m.group(1)
                canon = _CANON[dir_word.lower()]
                target = next((t for t in teeth if t.start == m.start(3)), None)
                if target is None:
                    continue
                before = [t for t in teeth if t.end <= m.start()]
                if not before:
                    continue
                subject = before[-1]
                if subject.key() == target.key():
                    continue
                if kind == 'relative' and _CLAUSE_BREAK.search(sent[subject.end:m.start()]):
                    continue  # subject belongs to another clause — not a claim about it
                rel = relation(subject, target)
                # anterior/posterior only meaningful within one quadrant
                if dir_word.lower() in ('anterior', 'posterior') and subject.quad != target.quad:
                    continue
                if rel == 'same':
                    continue
                span = m.group(0)
                if rel == 'cross-jaw':
                    issues.append({
                        'class': 'direction', 'sentence': sent, 'span': span,
                        'message': (f"Direction check: '{span}' relates {subject.label} to "
                                    f"{target.label}, which is in the other jaw — mesial/distal "
                                    f"describe position along one arch. Check the tooth or the term."),
                        'options': [],
                    })
                    continue
                # 'towards': claim is target lies <canon> of subject.
                # 'relative': claim is subject lies <canon> of target, i.e. target lies opposite.
                claimed = canon if kind == 'towards' else _SWAP[canon]
                if rel == claimed:
                    continue
                opt_swap = _swap_dir_in_span(span, dir_word)
                nb = neighbour(subject, canon if kind == 'towards' else _SWAP[canon])
                opt_tooth = _replace_tooth_in_span(span, m.group(3), nb.label) if nb else None
                options = [o for o in (opt_swap, opt_tooth) if o and o != span]
                actual = 'mesial' if rel == 'mesial' else 'distal'
                issues.append({
                    'class': 'direction', 'sentence': sent, 'span': span,
                    'message': (f"Direction check: '{span}' — {target.label} lies {actual} to "
                                f"{subject.label} (mesial = towards the midline). "
                                f"Either the direction or the tooth is wrong."),
                    'options': options,
                    'subject': subject.label, 'target': target.label,
                })
    return issues


# ---------------------------------------------------------------------------
# Check 2 — structure placed in the wrong jaw
# ---------------------------------------------------------------------------

_UPPER_ONLY = re.compile(
    r'\b(maxillary sinus|antrum|antral|sinus floor|nasal floor|nasal cavity|nasopalatine|'
    r'tuberosity|palatal(?:ly)?|palate)\b', re.IGNORECASE)
_LOWER_ONLY = re.compile(
    r'\b(ID canal|ID nerve canal|IDC|IDNC|IDN|inferior dental|inferior alveolar|mandibular canal|'
    r'mental foramen|mental nerve|genial tubercles?|lingual foramen|submandibular fossa|'
    r'lingual(?:ly)?)\b', re.IGNORECASE)


def check_structure_jaw(text):
    issues = []
    # A sentence that names no tooth inherits the jaw of the whole text, but only
    # when every tooth in the text is in one jaw (e.g. a lower-only scan whose
    # 'rest normal' expansion mentions the antral floor).
    text_jaws = {t.jaw for t in find_teeth(text)}
    for sent in split_sentences(text):
        teeth = find_teeth(sent)
        jaws = {t.jaw for t in teeth}
        if not teeth and len(text_jaws) == 1:
            jaws = set(text_jaws)
        if len(jaws) != 1:
            continue
        jaw = next(iter(jaws))
        wrong = _LOWER_ONLY if jaw == 'upper' else _UPPER_ONLY
        for m in wrong.finditer(sent):
            term = m.group(1)
            labels = ', '.join(sorted({t.label for t in teeth})) or f'a {jaw}-jaw-only scan'
            if term.lower().startswith('lingual'):
                msg = (f"Anatomy check: '{term}' used with upper teeth ({labels}) — the inner "
                       f"aspect of the maxilla is usually described as palatal. Check.")
            elif term.lower().startswith('palat'):
                msg = (f"Anatomy check: '{term}' used with lower teeth ({labels}) — the mandible "
                       f"has no palatal aspect; did you mean lingual?")
            else:
                other = 'maxillary' if jaw == 'lower' else 'mandibular'
                msg = (f"Anatomy check: '{term}' is a {other} structure, but this sentence refers "
                       f"only to {jaw} teeth ({labels}). Check the tooth or the structure.")
            issues.append({'class': 'anatomy', 'sentence': sent, 'span': term,
                           'message': msg, 'options': []})
            break  # one anatomy flag per sentence is enough
    return issues


# ---------------------------------------------------------------------------
# Check 3 — tooth stated absent, then described as present
# ---------------------------------------------------------------------------

_TOOTH_LIST = r'((?:' + _TOOTH_PAT + r'(?:\s*(?:,|and|&)\s*(?:the\s+)?)?)+)'
_ABSENT_AFTER = re.compile(_TOOTH_LIST + r'\s+(?:is|are)\s+(?:considered\s+|also\s+)?(?:absent|missing)', re.IGNORECASE)
_ABSENT_BEFORE = re.compile(r'\babsen(?:t|ce)\s+of\s+(?:the\s+)?' + _TOOTH_LIST, re.IGNORECASE)
# Words anywhere near the mention that mean "this is about the gap, not a tooth".
_ABSENT_CONTEXT = re.compile(
    r'\b(absent|absence|missing|edentulous|extract\w*|implant|healed|infill|pontic|'
    r'replacement|not (?:within|in|included)|field[- ]of[- ]view|FOV)\b',
    re.IGNORECASE)
# Site nouns count only when directly attached to the tooth ("the LR4 site",
# "socket of LR4") — otherwise "PDL space" etc. would hide a real error.
_SITE_AFTER = re.compile(r'^\s*(?:site|space|socket|region|ridge|gap|area)\b', re.IGNORECASE)
_SITE_BEFORE = re.compile(r'\b(?:site|space|socket|region|ridge|gap|area)\s+(?:of\s+)?(?:the\s+)?$',
                          re.IGNORECASE)


def check_absent_then_described(text):
    absent = {}
    sentences = split_sentences(text)
    for i, sent in enumerate(sentences):
        for rx in (_ABSENT_AFTER, _ABSENT_BEFORE):
            for m in rx.finditer(sent):
                for t in find_teeth(m.group(1)):
                    absent.setdefault(t.key(), (t.label, i))
    issues = []
    for key, (label, idx) in absent.items():
        for j, sent in enumerate(sentences):
            if j == idx:
                continue
            for t in find_teeth(sent):
                if t.key() != key:
                    continue
                # Text right around the mention — skip if it is about the site/space.
                window = sent[max(0, t.start - 30):t.end + 30]
                if _ABSENT_CONTEXT.search(window):
                    continue
                if _SITE_AFTER.match(sent[t.end:]) or _SITE_BEFORE.search(sent[:t.start]):
                    continue
                issues.append({
                    'class': 'identity', 'sentence': sent, 'span': t.text,
                    'message': (f"Consistency check: {label} is stated to be absent, but a later "
                                f"sentence describes it: \"{sent[:140]}\". Check the tooth number."),
                    'options': [],
                })
                break
    return issues


# ---------------------------------------------------------------------------
# Check 4 — clinical question tooth vs report (side / jaw mix-up)
# ---------------------------------------------------------------------------

_RANGE_RE = re.compile(r'(' + _TOOTH_PAT + r')\s*(?:-|–|to)\s*(' + _TOOTH_PAT + r'|[1-8]\b)', re.IGNORECASE)


def _covered_by_range(text, tooth):
    for m in _RANGE_RE.finditer(text or ''):
        a = find_teeth(m.group(1))[0]
        b_teeth = find_teeth(m.group(2))
        b = b_teeth[0] if b_teeth else Tooth(a.quad, int(m.group(2)), False)
        if a.jaw != tooth.jaw or b.jaw != a.jaw:
            continue
        xa = a.pos * (-1 if a.side == 'right' else 1)
        xb = b.pos * (-1 if b.side == 'right' else 1)
        xt = tooth.pos * (-1 if tooth.side == 'right' else 1)
        if min(xa, xb) <= xt <= max(xa, xb):
            return True
    return False


def check_question_laterality(clinical_question, report_text):
    q_teeth = {t.key(): t for t in find_teeth(clinical_question)}
    if not q_teeth:
        return []
    r_teeth = {t.key(): t for t in find_teeth(report_text)}
    issues = []
    for key, qt in q_teeth.items():
        if key in r_teeth or _covered_by_range(report_text, qt):
            continue
        mirrors = []
        for mk in ((qt.quad[0] + ('L' if qt.side == 'right' else 'R'), qt.pos, qt.deciduous),
                   (('L' if qt.jaw == 'upper' else 'U') + qt.quad[1], qt.pos, qt.deciduous)):
            if mk in r_teeth:
                mirrors.append(r_teeth[mk].label)
        if mirrors:
            issues.append({
                'class': 'laterality', 'sentence': '', 'span': qt.label,
                'message': (f"Laterality check: the clinical question asks about {qt.label}, but the "
                            f"report describes {', '.join(mirrors)} and never {qt.label}. "
                            f"Check side/jaw."),
                'options': [],
            })
    return issues


# ---------------------------------------------------------------------------
# Check 5 — classification label contradicts its own pattern (closed tables)
# ---------------------------------------------------------------------------

VERTUCCI = {
    '1-1': 1, '2-1': 2, '1-2-1': 3, '2-2': 4, '1-2': 5, '2-1-2': 6, '1-2-1-2': 7, '3-3': 8,
}
_ROMAN = {'I': 1, 'II': 2, 'III': 3, 'IV': 4, 'V': 5, 'VI': 6, 'VII': 7, 'VIII': 8}
_INT_ROMAN = {v: k for k, v in _ROMAN.items()}
_CONFIG_RE = re.compile(r'(?<![\d.])([1-3](?:\s*[-–]\s*[1-3]){1,3})(?![\d.]|\s*mm)')
_TYPE_RE = re.compile(r'\btype\s+(VIII|VII|VI|IV|V|III|II|I|[1-8])\b', re.IGNORECASE)


def check_vertucci(text):
    issues = []
    for sent in split_sentences(text):
        low = sent.lower()
        if 'vertucci' not in low and not ('canal' in low and 'type' in low):
            continue
        configs = [m for m in _CONFIG_RE.finditer(sent)]
        types = [m for m in _TYPE_RE.finditer(sent)]
        if len(configs) != 1 or len(types) != 1:
            continue
        cfg = re.sub(r'\s*[-–]\s*', '-', configs[0].group(1))
        expected = VERTUCCI.get(cfg)
        if expected is None:
            continue
        raw = types[0].group(1)
        stated = _ROMAN.get(raw.upper()) if not raw.isdigit() else int(raw)
        if stated == expected:
            continue
        good = _INT_ROMAN[expected] if not raw.isdigit() else str(expected)
        tm = types[0]
        fixed_sentence = sent[:tm.start(1)] + good + sent[tm.end(1):]
        issues.append({
            'class': 'classification', 'sentence': sent, 'span': sent,
            'fixed_sentence': fixed_sentence,
            'message': (f"Classification check: a {cfg} canal configuration is Vertucci type "
                        f"{_INT_ROMAN[expected]}, not type {raw}."),
            'options': [],
        })
    return issues


# ---------------------------------------------------------------------------
# Check 6 — measurement form
# ---------------------------------------------------------------------------

_DIMS_AXES_RE = re.compile(
    r'(\d+(?:\.\d+)?(?:\s*[x×]\s*\d+(?:\.\d+)?)*)\s*mm\s*\(\s*([A-Za-z]{2}(?:\s*[x×]\s*[A-Za-z]{2})*)\s*\)')
_PLACEHOLDER_RE = re.compile(r'\[[^\[\]\n]*\]')


def _digit_measure_placeholders(text):
    """Placeholders holding a millimetre value. Tooth labels (UL2, LR8) and
    words containing 'mm' (summary, comment) are not measurements."""
    out = []
    for m in _PLACEHOLDER_RE.finditer(text or ''):
        inner = re.sub(_TOOTH_PAT, ' ', m.group(0), flags=re.IGNORECASE)
        if re.search(r'\bmm\b', inner) and re.search(r'\d', inner):
            out.append(m)
    return out


_PH_NUMBER = re.compile(r'(?<![A-Za-z\d.])\d+(?:\.\d+)?(?![\d.])')


def blank_placeholder_numbers(report, fill_ins):
    """A measurement placeholder is for the trainee to measure: any number the
    AI put inside one becomes '__' (tooth labels such as LR8 are untouched).
    Fixes the text and the matching chip in place, whichever model wrote it."""
    for m in reversed(_digit_measure_placeholders(report)):
        old = m.group(0)
        teeth = [t.span() for t in re.finditer(_TOOTH_PAT, old, flags=re.IGNORECASE)]
        new = _PH_NUMBER.sub(
            lambda n: n.group(0) if any(a <= n.start() < b for a, b in teeth) else '__', old)
        if new == old:
            continue
        report = report[:m.start()] + new + report[m.end():]
        for fi in fill_ins:
            if isinstance(fi, dict) and fi.get('placeholder') == old:
                fi['placeholder'] = new
    return report


def check_measurements(text, is_output=False):
    issues = []
    for m in _DIMS_AXES_RE.finditer(text or ''):
        n_vals = len(re.findall(r'\d+(?:\.\d+)?', m.group(1)))
        n_axes = len(re.findall(r'[A-Za-z]{2}', m.group(2)))
        if n_vals != n_axes:
            issues.append({
                'class': 'measurement', 'sentence': m.group(0), 'span': m.group(0),
                'message': (f"Measurement check: '{m.group(0)}' gives {n_vals} value(s) but "
                            f"{n_axes} axis label(s)."),
                'options': [],
            })
    if is_output:
        for m in _digit_measure_placeholders(text):
            issues.append({
                'class': 'measurement', 'sentence': m.group(0), 'span': m.group(0),
                'message': (f"Measurement check: the placeholder '{m.group(0)}' contains a number "
                            f"that was not in your draft — measure it yourself."),
                'options': [],
            })
    return issues


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

# Sentences addressed to the reviewer/trainee rather than the referrer. In the
# report body they look like findings and get copied to PACS unnoticed, so any
# such sentence outside a placeholder becomes a chip that must be resolved.
_VERIFY_VERB = r"(?:confirmed|clarified|verified|checked|determined|assessed|established|excluded)"
_TO_REFERRER = r"(?!\s+(?:clinically|by\s+(?:the\s+)?(?:referring|treating|operating)\b))"
_REVIEWER_LANG = re.compile(
    r"\b(?:requires?|needs?|warrants?)\s+(?:further\s+)?(?:clarification|confirmation|checking|verification)\b"
    + _TO_REFERRER +
    r"|\b(?:should|must|needs?\s+to|has\s+to|is\s+to|are\s+to|to|yet\s+to)\s+be\s+" + _VERIFY_VERB + r"\b"
    + _TO_REFERRER +
    r"|\bif\s+(?:this\s+is\s+|it\s+is\s+|these\s+are\s+)?confirmed\b"
    r"|\bTBC\b"
    r"|\bplease\s+(?:confirm|check|verify|clarify|review|select)\b"
    r"|\btrainee\b"
    r"|\b(?:the\s+)?(?:operating\s+|referring\s+|treating\s+)?(?:surgeon|clinician|referrer|dentist|practitioner)\s+(?:should|must|may\s+wish\s+to|is\s+advised\s+to)\b"
    r"|\b(?:in|from|per)\s+the\s+draft\b"
    r"|\b(?:check|verify|confirm)\s+(?:on\s+)?the\s+images\b"
    r"|\bunclear\s+from\s+the\s+(?:draft|description|report)\b",
    re.IGNORECASE)


def _outside_brackets(text, pos):
    return text.count('[', 0, pos) <= text.count(']', 0, pos)


def check_reviewer_language(text):
    """Report-body sentences that speak to the reviewer, not the referrer."""
    issues = []
    for m in _REVIEWER_LANG.finditer(text or ''):
        if not _outside_brackets(text, m.start()):
            continue
        starts = [text.rfind('. ', 0, m.start()) + 2, text.rfind('\n', 0, m.start()) + 1]
        c = text.rfind('Comment: ', 0, m.start())
        if c >= 0:
            starts.append(c + len('Comment: '))
        start = max(starts)
        lab = re.match(r'(?:UR|UL|LR|LL)\S{0,3}:\s*', text[start:m.start()])
        if lab:
            start += lab.end()
        end = text.find('.', m.end())
        nl = text.find('\n', m.end())
        end = len(text) if end < 0 else end + 1
        if 0 <= nl < end:
            end = nl
        span = text[start:end].strip()
        if not span or '[' in span or ']' in span:
            continue
        if any(i['span'] == span for i in issues):
            continue
        issues.append({
            'class': 'reviewer_language', 'span': span,
            'message': ('Report text addressed to the reviewer, not the referrer ("' + m.group(0)
                        + '"). Check the images, then rewrite it as a finding or remove it.'),
        })
    return issues


_LABEL_DASH = re.compile(
    r'(^|\n|:\s|\.\s)((?:UR|UL|LR|LL)(?:\s?[1-8]|[A-E])\b'
    r'(?:\s*(?:,|and|to|-)\s*(?:UR|UL|LR|LL)(?:\s?[1-8]|[A-E])\b)*)\s*[\u2014\u2013]\s*(?=[A-Z])')


def normalise_label_dashes(text):
    """'LL8 — The LL8 is...' -> 'LL8: The LL8 is...'. Bracketed spans (chips)
    are left untouched so placeholders still match their fill-ins."""
    parts = re.split(r'(\[[^\[\]\n]*\])', text or '')
    for i in range(0, len(parts), 2):
        parts[i] = _LABEL_DASH.sub(lambda m: m.group(1) + m.group(2) + ': ', parts[i])
    return ''.join(parts)


_NEG_RE = re.compile(r"\b(?:no|without)\s+(?:definite|distinct|clear|obvious|convincing|evidence\s+of|"
                     r"radiographic\s+evidence\s+of)?\s*([^.;\n]{3,120})", re.IGNORECASE)
_GENERIC = set("""identified evidence definite distinct further finding findings significant demonstrated
noted visible seen appears appear there which although though should within region clear obvious
convincing radiographic imaging images image present abnormality abnormal change changes feature
features other elsewhere about approximately associated""".split())


def _key_words(fragment):
    return [w for w in re.findall(r'[a-z]{5,}', fragment.lower()) if w not in _GENERIC]


def check_invented_negatives(report, draft):
    """Negative statements in the AI report about something the draft never
    mentions (e.g. 'no fracture line is identified' when the draft is silent on
    fractures). An invented negative is an invented finding."""
    issues = []
    if not report or not draft:
        return issues
    draft_l = draft.lower()
    # 'rest normal' shorthand licenses expanded normal/negative statements.
    if re.search(r'\b(?:rest|remainder|otherwise|remaining\s+\w+)\b[^.\n]{0,25}\b(?:normal|unremarkable|nad)\b',
                 draft_l):
        return issues
    for m in _NEG_RE.finditer(report):
        line = report[report.rfind('\n', 0, m.start()) + 1:]
        if re.match(r'\s*no\s+(?:confirmed\s+)?caries\s+or\s+apical\s+pathology\s+elsewhere', line,
                    re.IGNORECASE):
            continue  # house closing line
        if not _outside_brackets(report, m.start()):
            continue
        keys = _key_words(m.group(1))
        if not keys or any(k in draft_l or k[:-1] in draft_l for k in keys):
            continue
        start = max(report.rfind('. ', 0, m.start()) + 2, report.rfind('\n', 0, m.start()) + 1)
        c = report.rfind('Comment: ', 0, m.start())
        if c >= 0 and c + 9 > start:
            start = c + 9
        end = report.find('.', m.end())
        end = len(report) if end < 0 else end + 1
        span = report[start:end].strip()
        if not span or '[' in span or ']' in span or any(i['span'] == span for i in issues):
            continue
        issues.append({
            'class': 'invented_negative', 'span': span,
            'message': ('The report states a negative finding your draft does not contain ("'
                        + span[:80] + '"). Check the images: keep it only if you assessed this.'),
        })
    return issues


def validate_text(text, clinical_question='', is_output=False):
    issues = []
    issues += check_directions(text)
    issues += check_structure_jaw(text)
    issues += check_absent_then_described(text)
    issues += check_vertucci(text)
    issues += check_measurements(text, is_output=is_output)
    if clinical_question:
        issues += check_question_laterality(clinical_question, text)
    return issues


_ACCEPT_REJECT_HINT = 'Insert to include, or Remove to omit.'


def _ensure_orphan_fill_ins(parsed):
    """Every [bracketed placeholder] in report_text must have a fill-in chip."""
    report = parsed.get('report_text') or ''
    have = {fi.get('placeholder') for fi in parsed.get('fill_ins', [])}
    for m in re.finditer(r'\[[^\[\]\n]{2,300}\]', report):
        ph = m.group(0)
        if ph in have or any(ph in h for h in have if h):
            continue
        inner = ph[1:-1].strip()
        if re.fullmatch(r'[_\s.x×mm]*', inner) or '__' in inner:
            parsed.setdefault('fill_ins', []).append({
                'placeholder': ph, 'label': 'Missing value', 'type': 'free_text',
                'hint': 'Measure on the images and enter, or remove.'})
        else:
            parsed.setdefault('fill_ins', []).append({
                'placeholder': ph, 'label': 'Optional line', 'type': 'options',
                'options': [inner], 'hint': _ACCEPT_REJECT_HINT})
        have.add(ph)


def _chip(report, fill_ins, iss):
    """Turn a surviving impossible phrase into an options fill-in (never guesses)."""
    span = iss['span']
    if not iss.get('options') or span not in report or ('[' + span + ']') in report:
        return report
    ph = '[' + span + ']'
    fill_ins.append({
        'placeholder': ph, 'label': 'Check direction' if iss['class'] == 'direction' else 'Check',
        'type': 'options', 'options': iss['options'] + [span],
        'hint': iss['message'] + ' Choose the wording that matches the images '
                '(the last option keeps your original).',
    })
    # Every copy (e.g. findings AND Comment) shares one chip: the frontend
    # replaces all occurrences of a placeholder, so one choice fixes both.
    return report.replace(span, ph)


_COURTESY_RE = re.compile(r'\[Thank you for referring[^\]\n]*\]\s*\n?', re.IGNORECASE)


def _courtesy_below_referral(head, rest):
    """The courtesy line belongs directly below the referral section, never above it."""
    m = _COURTESY_RE.search(head)
    if not m:
        return head, rest
    line = m.group(0).strip()
    head = (head[:m.start()] + head[m.end():]).lstrip('\n')
    if not head.endswith('\n'):
        head += '\n'
    return head, '\n' + line + '\n\n' + rest.lstrip('\n')


# ---------------------------------------------------------------------------
# Artefact chip: offered (never asserted) when the draft reports a finding at a
# high-density object, where beam hardening can mimic or mask it.
# ---------------------------------------------------------------------------

ARTEFACT_LINE = ("Beam hardening and streak artefacts associated with the dental restorations "
                 "partially obscure the crowns of the present dentition and may mask/mimic dental "
                 "caries.")
_DENSE_OBJECT = re.compile(
    r'\b(restor\w*|filling|amalgam|composite|crowned|(?:metal|porcelain|pfm|full|ceramic)[- ]crown|'
    r'post(?![-\w])|obturat\w*|gutta|root[- ]?fill\w*|implant\w*|metal\w*)\b', re.IGNORECASE)
_NEAR_FINDING = re.compile(
    r'\b(radiolucen\w*|lucen\w*|caries|carious|defect|gap|void|resorption|widen\w*|'
    r'fracture\w*|crack\w*|lesion|rarefaction)\b', re.IGNORECASE)
_ARTEFACT_WORD = re.compile(r'\barte?[fi]act\w*|beam[- ]hardening|streak', re.IGNORECASE)
_ARTEFACT_HINT = ("A finding lies next to a restoration or other dense object; beam hardening can "
                  "mimic or hide it. Insert only if artefact limited your assessment, otherwise Remove.")


def needs_artefact_chip(draft):
    """True if one draft sentence names a dense object AND a finding, and the draft
    itself never mentions artefact (then the trainee's own wording is used)."""
    if not draft or _ARTEFACT_WORD.search(draft):
        return False
    return any(_DENSE_OBJECT.search(s) and _NEAR_FINDING.search(s)
               for s in split_sentences(draft))


def _apply_artefact_chip(report, fill_ins, draft):
    """Guarantee the artefact line is a chip, never asserted prose (unless the
    trainee raised artefact themselves)."""
    if _ARTEFACT_WORD.search(draft or ''):
        return report
    ph = '[' + ARTEFACT_LINE + ']'
    # AI-written artefact prose the draft never mentioned -> replace with the chip.
    for sent in split_sentences(report):
        if _ARTEFACT_WORD.search(sent) and sent in report and not _inside_brackets(report, sent):
            report = report.replace(sent, ph if ph not in report else '', 1)
    if needs_artefact_chip(draft) and ph not in report:
        m = re.search(r'^[^\n]*no further finding[^\n]*$', report, re.IGNORECASE | re.MULTILINE) \
            or re.search(r'^\s*comment\s*:', report, re.IGNORECASE | re.MULTILINE) \
            or re.search(r'^\[please note', report, re.IGNORECASE | re.MULTILINE)
        if m:
            report = report[:m.start()] + ph + '\n\n' + report[m.start():]
        else:
            report = report.rstrip() + '\n\n' + ph
    if ph in report and not any(fi.get('placeholder') == ph for fi in fill_ins):
        fill_ins.append({'placeholder': ph, 'label': 'Artefact line', 'type': 'options',
                         'options': [ARTEFACT_LINE], 'hint': _ARTEFACT_HINT})
    return re.sub(r'\n{3,}', '\n\n', report)


def _inside_brackets(text, fragment):
    i = text.find(fragment)
    return i >= 0 and text.rfind('[', 0, i) > text.rfind(']', 0, i)


def apply_validation(parsed, draft='', clinical_question=''):
    """Run the deterministic net over the draft and the AI output; mutate parsed.

    Adds visible soft warnings, turns surviving impossible phrases into options
    fill-ins, auto-corrects closed-table classification errors in report_text,
    and guarantees every placeholder has a chip. Returns the list of issues.
    """
    full_report = parsed.get('report_text') or ''
    report_head, report = split_referral(full_report)
    report_head, report = _courtesy_below_referral(report_head, report)
    _draft_head, draft = split_referral(draft)
    warnings = list(parsed.get('soft_warnings') or [])
    fill_ins = list(parsed.get('fill_ins') or [])
    corrections = list(parsed.get('corrections') or [])
    seen_msgs = set()
    all_issues = []

    def warn(msg):
        if msg not in seen_msgs:
            seen_msgs.add(msg)
            warnings.append(msg)

    report = blank_placeholder_numbers(report, fill_ins)
    out_issues = validate_text(report, clinical_question, is_output=True) if report else []
    draft_issues = validate_text(draft, clinical_question) if draft else []
    out_spans = {(i['class'], i['span']) for i in out_issues}

    for iss in out_issues:
        all_issues.append(iss)
        if iss['class'] == 'classification' and iss.get('fixed_sentence') and iss['span'] in report:
            report = report.replace(iss['span'], iss['fixed_sentence'], 1)
            corrections.append({'original': iss['span'], 'suggested': iss['fixed_sentence'],
                                'reason': iss['message'][:120], 'type': 'terminology'})
            warn(iss['message'] + ' Corrected in the report — please confirm.')
            continue
        report = _chip(report, fill_ins, iss)
        warn(iss['message'])

    for iss in draft_issues:
        if (iss['class'], iss['span']) in out_spans:
            continue
        all_issues.append(iss)
        # The AI may split the sentence so the output alone no longer shows the
        # error (e.g. tooth in the previous sentence) — if the draft's wrong
        # phrase survives verbatim, still give it a chip.
        if iss.get('options') and iss['span'] in report:
            report = _chip(report, fill_ins, iss)
            warn(iss['message'])
            continue
        if report and iss['class'] in ('direction', 'anatomy', 'classification', 'identity'):
            warn(iss['message'] + ' (This was in your draft — confirm the final report states '
                 'what you actually saw.)')
        else:
            warn(iss['message'])

    # Reviewer-directed sentences in the body become a chip the trainee must
    # rewrite or remove, so they cannot be copied to PACS by accident.
    if report:
        for iss in check_reviewer_language(report):
            all_issues.append(iss)
            ph = '[' + iss['span'] + ']'
            if iss['span'] in report and ph not in report:
                report = report.replace(iss['span'], ph)
                fill_ins.append({
                    'placeholder': ph, 'label': 'Rewrite or remove', 'type': 'free_text',
                    'options': [],
                    'hint': ('This sentence speaks to the reviewer, not the referrer. Check the '
                             'images, then type the finding as it should read, or remove it.'),
                })
            warn(iss['message'])
        for iss in check_invented_negatives(report, draft):
            all_issues.append(iss)
            ph = '[' + iss['span'] + ']'
            if iss['span'] in report and ph not in report:
                report = report.replace(iss['span'], ph)
                fill_ins.append({
                    'placeholder': ph, 'label': 'Not in your draft', 'type': 'options',
                    'options': [iss['span']],
                    'hint': ('Your draft does not mention this. Keep it only if you checked it on '
                             'the images; otherwise remove it or type what you saw.'),
                })
            warn(iss['message'])
        report = _apply_artefact_chip(report, fill_ins, draft)
        report = normalise_label_dashes(report)

    parsed['report_text'] = report_head + report if full_report else full_report
    parsed['fill_ins'] = fill_ins
    parsed['corrections'] = corrections
    parsed['soft_warnings'] = warnings
    _ensure_orphan_fill_ins(parsed)
    parsed['validator_issues'] = [{'class': i['class'], 'message': i['message']} for i in all_issues]
    return all_issues


# ---------------------------------------------------------------------------
# Clinical question found inside a pasted draft
# ---------------------------------------------------------------------------

_CQ_HEADINGS = re.compile(
    r'^\s*(questions?\s+for\s+the\s+radiologist|clinical\s+indications?|clinical\s+details|'
    r'clinical\s+(?:history|information|question)|reason\s+for\s+(?:referral|scan)|'
    r'referral\s+(?:reason|details|question))\s*:?\s*(.*)$', re.IGNORECASE)
_SECTION_END = re.compile(
    r'^\s*(findings|report|radiology\s+report|impression|comment|conclusion)\b\s*:?', re.IGNORECASE)


def split_referral(text):
    """Split text into (referral_section, rest).

    The referral section ('Questions for the Radiologist' etc.) is the
    referrer's words, kept unchanged at the top of the report. It must not be
    validated as findings (its tooth would always 'match' the question) and
    must never be turned into chips.
    """
    lines = (text or '').split('\n')
    for i, line in enumerate(lines):
        if not _CQ_HEADINGS.match(line):
            continue
        j = i + 1
        inline = bool(_CQ_HEADINGS.match(line).group(2).strip())
        seen_content = inline
        # "Heading: question text" on one line — the section is that line only;
        # otherwise the findings that follow would be swallowed into it.
        while not inline and j < len(lines):
            nxt = lines[j]
            if _SECTION_END.match(nxt) or _CQ_HEADINGS.match(nxt):
                break
            if not nxt.strip():
                if seen_content:
                    break
            else:
                seen_content = True
            j += 1
        head = '\n'.join(lines[:j])
        rest = '\n'.join(lines[j:])
        return head + ('\n' if rest else ''), rest
    return '', text or ''


def extract_clinical_question(draft):
    """Return the referral question text found under a recognised heading, or ''."""
    lines = (draft or '').splitlines()
    for i, line in enumerate(lines):
        m = _CQ_HEADINGS.match(line)
        if not m:
            continue
        collected = [m.group(2).strip()] if m.group(2).strip() else []
        for nxt in ([] if collected else lines[i + 1:]):
            if _SECTION_END.match(nxt) or _CQ_HEADINGS.match(nxt):
                break
            if not nxt.strip():
                if collected:
                    break
                continue
            collected.append(nxt.strip())
        text = ' '.join(collected).strip()
        if text:
            return text[:1000]
    return ''
