"""
Case-type frameworks for the CBCT reporting prompt — injected per case.

Only the frameworks relevant to THIS referral are sent with the request
(selected from the clinical question + draft). This keeps the system
prompt static and shorter, and stops the model from pattern-matching an
unrelated case type's content into the report.

Each framework lists what a consultant-grade report on that case type
must address, as GENERAL descriptors — no worked clinical examples, so
nothing case-specific can be copied into an unrelated report.

Sources: Patel & Harvey, Guidelines for reporting on CBCT scans (IEJ);
EADMFR/SEDENTEXCT; AAOMR implant imaging position paper; Winter, Pell &
Gregory and Ericson & Kurol classifications; settled oral-radiology
textbook knowledge (White & Pharoah). See docs plan for the full list.
"""
import re

# ---------------------------------------------------------------------------
# Framework texts
# ---------------------------------------------------------------------------

SURGICAL = (
    "SURGEON'S CHECKLIST — the referral concerns removal, extraction, exposure or surgery of a "
    "tooth, root, supernumerary or lesion. Read the draft as the OPERATING SURGEON planning that "
    "procedure and fill review.surgeon_checklist. For each item relevant to THIS case: status "
    "'stated' (the trainee's finding in a few words) or 'not stated' (note = a short question to "
    "the trainee). Not-stated items are QUESTIONS ONLY — never add them to report_text and never "
    "as placeholders, unless the item is needed to answer the referral question itself. Items "
    "(use those relevant; max 10, most decision-relevant first): position — angulation and depth / "
    "bone coverage; root number, form, divergence or fusion; root curvature or dilaceration — its "
    "level (cervical/middle/apical third) and DIRECTION relative to the path of removal (there is no "
    "validated angle threshold — never state one); bulbous or hypercementosed apex; ankylosis signs "
    "(PDL space / lamina dura); associated follicle, cyst or periapical lesion; dense bone at or "
    "around the roots and whether it is separate from or fused to the root (fusion suggests "
    "cementoblastoma; cemento-osseous dysplasia carries infection and healing risk after "
    "extraction); buccal and lingual/palatal cortical plate thickness or perforation (thin or absent "
    "lingual plate -> lingual nerve risk); adjacent tooth — resorption, distal cervical caries, "
    "contact, bone loss; ID canal — position relative to the roots, contact, cortical interruption, "
    "narrowing, deflection, darkening of the root; mental foramen / anterior loop; maxilla — antral "
    "floor relationship and intervening bone (oroantral communication risk), tuberosity bone, nasal "
    "floor, nasopalatine canal."
)

THIRD_MOLAR = (
    "THIRD MOLAR: angulation (Winter) and depth / ramus relationship (Pell & Gregory — use the "
    "reference table, and only if the trainee stated the features); crown and root form; "
    "relationship of each root to the ID canal — buccal, lingual, inferior or between the roots; "
    "contact without intervening bone; canal cortex intact or interrupted; canal narrowing or "
    "deflection; darkening of the root where crossed. CBCT does not show the nerve itself — describe "
    "the canal. Lingual cortical plate over the roots; second molar — distal cervical caries, "
    "resorption, bone loss; pericoronal space and any cystic change. Upper third molars: antral "
    "floor relationship and intervening bone, tuberosity."
)

CANINE = (
    "ECTOPIC / UNERUPTED CANINE: for each canine — position in three planes (buccal / mid-alveolar / "
    "palatal; mesio-distal relative to the adjacent incisor and premolar roots; vertical level of "
    "the cusp relative to the bony crest and adjacent roots); long-axis angulation; contact with each "
    "adjacent root and, for each contact, presence and grade of root resorption (Ericson & Kurol — "
    "use the reference table; describe location along the root); follicle width and any cystic "
    "change; ankylosis signs; root form and apex relationship to the nasal floor / antrum; retained "
    "deciduous canine and its root status. Describe — the choice between exposure and alignment, "
    "removal or monitoring belongs to the orthodontist/surgeon."
)

SUPERNUMERARY = (
    "SUPERNUMERARY / ODONTOME: number; morphology (conical, tuberculate, supplemental, odontome — "
    "use the definitions in the glossary); orientation (normal, inverted, horizontal); position — "
    "buccal or palatal, vertical level, relation to the midline; relationship to the nasopalatine "
    "canal, nasal floor and adjacent permanent roots (contact, displacement, resorption, fusion); "
    "effect on eruption of the permanent dentition; depth from the buccal and palatal cortices "
    "(surgical access); follicle / cystic change; ankylosis signs. Size only if the trainee "
    "measured it."
)

ENDODONTIC = (
    "ENDODONTIC (Patel & Harvey report content): for each tooth in question — coronal status "
    "(restoration, access cavity; CBCT is not a primary caries test — state the artefact limitation "
    "only if the trainee flagged it); root number, curvature and canal configuration (Vertucci — "
    "reference table only); root filling — apical extent, density/voids, unfilled canals, posts, "
    "separated instruments, perforation or near-perforation; root resorption — internal vs external "
    "(cervical / inflammatory / replacement) and its location; root fracture signs (fracture line, "
    "isolated narrow or 'J-shaped' periradicular bone loss) — CBCT sensitivity for fracture is "
    "limited, especially near root fillings; periapical status — PDL space, lamina dura, and any "
    "lesion described by site, size, margins and effect on adjacent structures; relationship to "
    "the antral floor (mucosal thickening adjacent to an apex), ID canal and mental foramen. Express "
    "diagnostic confidence ('typical of' vs 'may represent A or B') and order differentials by "
    "likelihood."
)

LESION = (
    "JAW LESION (Patel & Harvey descriptors): site (periapical, pericoronal, inter-radicular, "
    "non-dental bone) and relationship to tooth roots; size in three labelled axes if measured; "
    "shape; margins (well/ill-defined, corticated, sclerotic, punched-out, moth-eaten); internal "
    "structure (radiolucent, radiopaque, mixed, ground-glass, septa, calcification); effects on "
    "surroundings — expansion, cortical thinning/perforation, displacement vs resorption of teeth, "
    "displacement or erosion of the ID canal / antral floor. Then a radiological impression with "
    "explicit confidence and differentials ordered by likelihood. Ask whether previous imaging "
    "exists for comparison. A monitoring interval only if the trainee proposes one or it is settled "
    "guidance — never invent one. Aggressive features (ill-defined destructive margins, cortical "
    "breach, spiking resorption, widened PDL of adjacent teeth) -> the Comment states urgent "
    "specialist referral / biopsy is advised."
)

SINUS = (
    "MAXILLARY SINUS / OROANTRAL: antral floor integrity; relationship of each relevant root to the "
    "floor and the intervening bone; mucosal thickening described as an imaging observation (never "
    "'sinusitis'), its location and whether it is adjacent to a tooth with apical disease (possible "
    "odontogenic source); dome-shaped soft tissue (retention cyst) described, not over-called; "
    "septa; ostium/drainage only if within the field of view; any defect or communication with the "
    "oral cavity described by site and size if measured. CBCT shows anatomy, not infection."
)

IMPLANT = (
    "IMPLANT PLANNING (UK house style): describe each planned site — healing of the socket/site "
    "(bone infill, residual socket outline), retained roots or residual odontogenic disease, graft "
    "or augmentation material, ridge form and angulation, relative bone quality/cortication; the "
    "limiting vital structures — ID canal (including anterior loop) and mental foramen in the "
    "posterior mandible, incisive canal anteriorly, antral floor with septa and lateral-wall vessels "
    "in the posterior maxilla, nasopalatine canal and nasal floor anteriorly; antral mucosa if "
    "posterior maxilla; apical status of the teeth adjacent to the site. In house style, estimate "
    "measurements are SHOWN ON THE IMAGES and the implant-planning disclaimers are included — do "
    "NOT add measurement placeholders to the prose unless the referrer explicitly asked for numbers "
    "in the report. Final measurements along the insertion axis are the surgeon's responsibility. "
    "For several sites, a short heading per site or quadrant is acceptable. If the trainee gave "
    "measurements, keep them with their axis labels; ridge height/width belong on the "
    "cross-sectional (bucco-lingual) reconstruction, not the panoramic one (hint method only)."
)

ORTHOGNATHIC = (
    "ORTHOGNATHIC / DENTOFACIAL: assess skeletal bases and left-right symmetry (ramus, condylar and "
    "body height); TMJ condylar morphology and fossa position; surgically-relevant dentition and "
    "impactions (third molars, ectopic teeth in osteotomy paths); the bilateral ID canal course "
    "relative to the buccal cortex (split-osteotomy relevant — note thin/dehiscent lingual bone); "
    "airway/nasal only if in the FOV and asked. CBCT provides the SUBSTRATE — formal cephalometric "
    "analysis and functional airway assessment are separate steps; state this. Cephalometric angles "
    "are measured on a synthesised lateral cephalogram or via 3D landmarks, NOT off an arbitrary "
    "slice.\n"
    "  FOV CAVEAT — skeletal class is only assessable if the volume CAPTURES the cranial-base "
    "landmarks: SNA/SNB need sella AND nasion; the Wits appraisal needs the functional occlusal "
    "plane with A and B points. On a small-volume dentoalveolar CBCT these lie OUTSIDE the field of "
    "view, so cephalometric skeletal-class assessment is NOT possible — say so plainly and defer to "
    "a lateral cephalogram / large-FOV study.\n"
    "  Reference knowledge (settled normal ranges — teaching only, NEVER the patient's own value): "
    "SNA normal ~82 degrees; SNB normal ~80 degrees; ANB = SNA minus SNB, 2-4 degrees -> skeletal "
    "Class I, >4 -> Class II, <2 or negative -> Class III; the Wits appraisal corroborates when "
    "sella/nasion are atypical. How-to hints describe the method (identify S, N, A-point, B-point on "
    "the synthesised cephalogram; derive ANB) — never the patient's angle."
)

FRAMEWORKS = {
    'surgical': SURGICAL,
    'third_molar': THIRD_MOLAR,
    'canine': CANINE,
    'supernumerary': SUPERNUMERARY,
    'endodontic': ENDODONTIC,
    'lesion': LESION,
    'sinus': SINUS,
    'implant': IMPLANT,
    'orthognathic': ORTHOGNATHIC,
}

# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

_TRIGGERS = {
    'surgical': r'\b(extract\w*|remov\w*|surg\w*|coronectomy|exposure|expose|take out|'
                r'odontectomy|enucleat\w*|excis\w*|xla|xtn)\b',
    'third_molar': r'\b(third molars?|wisdom|(?:UR|UL|LR|LL)\s?8)\b',
    'canine': r'\bcanines?\b|\b(?:UR|UL|LR|LL)\s?3\b(?=[^.]{0,60}\b(unerupted|ectopic|impact\w*|'
              r'palatal\w*|buccal\w*|position\w*|resorp\w*)\b)',
    'supernumerary': r'\b(supernumerar\w*|mesioden\w*|odontome?s?|extra tooth|supplemental)\b',
    'endodontic': r'\b(endo\w*|root canal|rct|root[- ]fill\w*|retreat\w*|missed canal|mb2|'
                  r'periapical|apical|apex|apices|pdl|root fracture|fractur\w*|resorption|'
                  r'perforation|vertucci|post)\b',
    'lesion': r'\b(lesion|cyst\w*|radiolucen\w*|radiopa\w*|mass|swelling|expansion|tumou?r|'
              r'sclero\w*|bony island|enostosis|dysplasia|ground[- ]glass|lucen\w*|opacit\w*)\b',
    'sinus': r'\b(sinus\w*|antr\w*|oro-?antral|oac|mucosal thickening|retention cyst)\b',
    'implant': r'\b(implants?|ridge|bone (?:height|width|volume)|graft\w*|augment\w*|edentulous|'
               r'socket)\b',
    'orthognathic': r'\b(orthognathic|skeletal class|cephalometr\w*|bsso|le ?fort|asymmetr\w*|'
                    r'osteotomy|sna|snb|anb)\b',
}
_TRIGGER_RE = {k: re.compile(v, re.IGNORECASE) for k, v in _TRIGGERS.items()}

# Selection priority when trimming (most procedure-defining first).
_PRIORITY = ['orthognathic', 'implant', 'canine', 'supernumerary', 'third_molar', 'surgical',
             'endodontic', 'lesion', 'sinus']
MAX_FRAMEWORKS = 4


def select_frameworks(clinical_question='', draft=''):
    """Return the framework keys relevant to this case (clinical question weighted first)."""
    cq = clinical_question or ''
    text = cq + '\n' + (draft or '')
    hits = {k for k, rx in _TRIGGER_RE.items() if rx.search(cq)}
    # The draft can add frameworks, but only for terms that are strong case-type signals —
    # 'apical' or 'sinus' in a routine normal sentence should not pull in a framework.
    strong_in_draft = {'third_molar', 'canine', 'supernumerary', 'implant', 'orthognathic'}
    hits |= {k for k in strong_in_draft if _TRIGGER_RE[k].search(text)}
    if not cq.strip():
        # No question anywhere: let the draft drive everything.
        hits |= {k for k, rx in _TRIGGER_RE.items() if rx.search(text)}
    # An impacted / unerupted tooth is almost always referred for its removal or exposure.
    if ('third_molar' in hits or 'canine' in hits or 'supernumerary' in hits) and \
            re.search(r'\b(impact\w*|unerupted|ectopic|embedded|remov\w*|extract\w*)\b', text, re.I):
        hits.add('surgical')
    ordered = [k for k in _PRIORITY if k in hits]
    return ordered[:MAX_FRAMEWORKS]


def framework_section(clinical_question='', draft=''):
    """Text block for the user prompt: the frameworks that apply to this case, or a note."""
    keys = select_frameworks(clinical_question, draft)
    if not keys:
        return ("CASE-TYPE FRAMEWORK FOR THIS CASE: none recognised — apply the general rules; "
                "leave review.surgeon_checklist empty.\n")
    body = "\n\n".join(FRAMEWORKS[k] for k in keys)
    where = ("review.surgeon_checklist" if 'surgical' in keys
             else "review.must_check (short questions)")
    head = ("CASE-TYPE FRAMEWORK(S) FOR THIS CASE — a REVIEWER'S CHECKLIST, NOT A REPORT TEMPLATE.\n"
            "Use it to judge the draft. Items the draft already covers: report them in house style. "
            "Items the draft does NOT mention: ask about them in " + where + " — do NOT write them "
            "into report_text and do NOT add placeholders for them. The ONLY exception is a "
            "measurement or observation that the referral question explicitly asks for — so when "
            "there is NO referral question, add NO placeholders at all (only the two accept/remove "
            "lines). Never describe a tooth, site or structure the trainee did not mention.\n\n")
    tail = "" if 'surgical' in keys else "\nThis is not a surgical referral: leave review.surgeon_checklist empty.\n"
    return head + body + "\n" + tail
