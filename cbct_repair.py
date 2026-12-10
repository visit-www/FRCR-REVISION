"""
CBCT second-read repair: Gemini finds, Claude fixes, the trainee decides.

The trainee clicks "Fix with AI" on the second-read warnings. Claude (Sonnet)
receives the draft, the CURRENT editor text and the flags, and returns small
patches. Every patch turns a flagged statement into a chip (fill-in), so the
trainee still chooses; nothing is rewritten silently. Patches are applied
deterministically and only where the flagged text still exists, so edits the
trainee made after the report appeared are never overwritten.
"""
import json
import logging
import re

from ai_client import call_claude

logger = logging.getLogger(__name__)

MAX_FLAGS = 6

SYSTEM_PROMPT = """You repair a UK dentomaxillofacial CBCT report after an independent second reader raised flags. You cannot see the images. The trainee's DRAFT is the only source of image observations.

For EACH flag, return one patch:
- "replace": the flagged statement is wrong (invented, altered, contradictory, misworded). "find" = an EXACT substring of the CURRENT REPORT (copy it character for character, a whole sentence or clause). "text" = the replacement, which must contain exactly ONE bracketed placeholder; "placeholder" = that bracketed token verbatim; "options" = each plausible correct reading supported by the draft (most likely first). For a statement the draft does not support at all, the options are the readings the trainee could choose after checking the images (e.g. both the positive and the negative answer), never a single invented answer.
- "insert_after": an observation or risk from the draft is MISSING from the report. "find" = an EXACT substring of the CURRENT REPORT after which it belongs (usually the end of a sentence, often in the Comment). "text" = " [sentence]" (leading space) with the whole sentence bracketed; "placeholder" = that bracketed sentence; "options" = [the sentence without brackets]. Write it in hedged UK report style; a risk reads 'features associated with an increased risk of <complication> ...'. Never an instruction to the clinician.
- "skip": the flag is not a real problem (the report is faithful to the draft and correct). Give the reason in "reason".

Rules: never invent findings, teeth, measurements or states; options are readings of the draft or the honest alternatives for something the trainee must check. No em dashes. UK spelling. "hint" max 30 words: what to check on the images and how to choose.

Return ONLY JSON:
{"patches": [{"flag": 0, "action": "replace|insert_after|skip", "find": "...", "text": "...", "placeholder": "[...]", "options": ["..."], "hint": "...", "reason": "..."}]}"""


def build_user_prompt(draft, report_text, flags, clinical_question=''):
    flag_lines = []
    for i, f in enumerate(flags[:MAX_FLAGS]):
        flag_lines.append(f"{i}. [{f.get('class', '')}] statement: \"{f.get('statement', '')}\"\n"
                          f"   issue: {f.get('issue', '')}\n   suggestion: {f.get('suggestion', '')}")
    return ("CLINICAL QUESTION:\n" + (clinical_question or '(none given)')
            + "\n\nTRAINEE'S DRAFT:\n" + draft[:12000]
            + "\n\nCURRENT REPORT (patch this text):\n" + report_text[:12000]
            + "\n\nSECOND-READ FLAGS:\n" + "\n".join(flag_lines))


def _parse(text):
    text = re.sub(r'^```(?:json)?|```$', '', (text or '').strip(), flags=re.MULTILINE).strip()
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        m = re.search(r'\{.*\}', text, re.DOTALL)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except (ValueError, TypeError):
            return []
    patches = data.get('patches', []) if isinstance(data, dict) else []
    return [p for p in patches if isinstance(p, dict)]


def apply_patches(report_text, patches):
    """Apply patches deterministically. Returns (new_text, fill_ins, results).

    A patch is applied only if its anchor text exists verbatim in the current
    report and its replacement carries exactly the declared placeholder.
    """
    text = report_text
    fill_ins, results = [], []
    for p in patches:
        action = p.get('action')
        flag = p.get('flag')
        if action == 'skip':
            results.append({'flag': flag, 'status': 'skipped', 'reason': str(p.get('reason', ''))[:300]})
            continue
        find = p.get('find') or ''
        new = p.get('text') or ''
        ph = (p.get('placeholder') or '').strip()
        options = [str(o).strip() for o in (p.get('options') or []) if str(o).strip()][:6]
        ok = (action in ('replace', 'insert_after') and find and find in text and ph
              and ph.startswith('[') and ph.endswith(']') and new.count(ph) == 1
              and ph not in text and options and len(re.findall(r'\[', new)) == 1)
        if not ok:
            results.append({'flag': flag, 'status': 'not_applied',
                            'reason': 'the flagged text is no longer in the report or the fix was malformed'})
            continue
        if action == 'replace':
            text = text.replace(find, new, 1)
        else:
            i = text.index(find) + len(find)
            text = text[:i] + new + text[i:]
        fill_ins.append({
            'placeholder': ph, 'label': 'Second read', 'type': 'options', 'options': options,
            'hint': str(p.get('hint', ''))[:300] or 'Check the images and choose, or remove.',
        })
        results.append({'flag': flag, 'status': 'applied'})
    return text, fill_ins, results


def repair(draft, report_text, flags, clinical_question='', existing_fill_ins=None):
    """Run the repair. Raises AIClientError on API failure (caller handles)."""
    flags = [f for f in (flags or []) if isinstance(f, dict) and f.get('issue')][:MAX_FLAGS]
    if not flags:
        return {'report_text': report_text, 'fill_ins': [], 'results': [], 'model': None,
                'input_tokens': 0, 'output_tokens': 0}
    raw, model_used, _tokens = call_claude(
        SYSTEM_PROMPT, build_user_prompt(draft, report_text, flags, clinical_question),
        model='claude-sonnet-4-6', max_tokens=3000, temperature=0.1, timeout=90,
        skip_preamble=True)
    usage = getattr(call_claude, 'last_usage', None) or {}
    new_text, new_fill_ins, results = apply_patches(report_text, _parse(raw))

    # Run the deterministic net over the patched text. Existing chips are
    # passed in so they are not re-created; only new chips are returned.
    try:
        import cbct_validator as v
        existing = [f for f in (existing_fill_ins or []) if isinstance(f, dict)]
        parsed = {'report_text': new_text, 'fill_ins': existing + new_fill_ins}
        v.apply_validation(parsed, draft, clinical_question)
        have = {f.get('placeholder') for f in existing}
        new_text = parsed['report_text']
        new_fill_ins = [f for f in parsed['fill_ins'] if f.get('placeholder') not in have]
    except Exception as exc:  # the net must never break the repair
        logger.warning("CBCT repair: validator pass failed: %s", exc)

    return {'report_text': new_text, 'fill_ins': new_fill_ins, 'results': results,
            'model': model_used, 'input_tokens': usage.get('input_tokens'),
            'output_tokens': usage.get('output_tokens')}
