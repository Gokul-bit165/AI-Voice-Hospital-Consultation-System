"""
tanglish_normalizer.py — Tamil-English (Tanglish) normalizer.

Converts common Tamil fillers and suffixes that appear in Indian
doctor dictation into standard English medical transcript format.

Design: pure Python regex, O(1) per substitution, zero dependencies.
Handles the most common patterns seen in Tamil Nadu hospital OP rooms.

Categories handled:
  1. Case/patient reference suffixes (-ku, -kku, -la, -le, -a, -ai)
  2. Tamil time/frequency words (erandu, moonu, nalai, etc.)
  3. Common filler words (konjam, romba, sari, etc.)
  4. Directional/spatial (moonjil-la, munn-la)
  5. Medical Tanglish phrases
  6. Common abbreviation expansions
"""
from __future__ import annotations

import re
import logging
from typing import List, Tuple

logger = logging.getLogger(__name__)


# ── Substitution table ────────────────────────────────────────────────────────
# Each entry: (regex_pattern, replacement, description)
# Patterns are applied in ORDER — put more specific patterns first.

SUBSTITUTION_RULES: List[Tuple[str, str, str]] = [

    # ── Suffix normalizations (patient-ku → patient) ───────────────────────
    (r'\bpatient[-\s]?ku\b',         'patient',         'patient-ku → patient'),
    (r'\bpatient[-\s]?kku\b',        'patient',         'patient-kku → patient'),
    (r'\bdoctor[-\s]?ku\b',          'doctor',          'doctor-ku → doctor'),
    (r'\bdoctor[-\s]?kku\b',         'doctor',          'doctor-kku → doctor'),
    (r'\bkid[-\s]?ku\b',             'child',           'kid-ku → child'),
    (r'\bchild[-\s]?ku\b',           'child',           'child-ku → child'),

    # ── Tamil time/place markers ───────────────────────────────────────────
    (r'\bnight[-\s]?la\b',           'at night',        'night-la → at night'),
    (r'\bnight[-\s]?le\b',           'at night',        'night-le → at night'),
    (r'\bmorning[-\s]?la\b',         'in the morning',  'morning-la → in the morning'),
    (r'\bmorning[-\s]?le\b',         'in the morning',  'morning-le → in the morning'),
    (r'\bafternoon[-\s]?la\b',       'in the afternoon','afternoon-la → in the afternoon'),
    (r'\bevening[-\s]?la\b',         'in the evening',  'evening-la → in the evening'),
    (r'\bfood[-\s]?ku\b',            'with food',       'food-ku → with food'),
    (r'\bfood[-\s]?kku\b',           'with food',       'food-kku → with food'),

    # ── Tamil frequency/number words ────────────────────────────────────────
    (r'\berandu\s+times?\b',         'twice',           'erandu times → twice'),
    (r'\berandu\b',                   'two',             'erandu → two'),
    (r'\bmoonu\s+times?\b',          'thrice',          'moonu times → thrice'),
    (r'\bmoonu\b',                    'three',           'moonu → three'),
    (r'\bnaalu\b',                    'four',            'naalu → four'),
    (r'\bainthu\b',                   'five',            'ainthu → five'),
    (r'\baru\b',                      'six',             'aru → six'),
    (r'\boru\s+week\b',               'one week',        'oru week → one week'),
    (r'\boru\s+month\b',              'one month',       'oru month → one month'),
    (r'\boru\s+day\b',                'one day',         'oru day → one day'),
    (r'\boru\s+tablet\b',             'one tablet',      'oru tablet → one tablet'),
    (r'\berandu\s+tablet\b',          'two tablets',     'erandu tablet → two tablets'),
    (r'\bmoonu\s+tablet\b',           'three tablets',   'moonu tablet → three tablets'),

    # ── Tamil quantifiers / modifiers ────────────────────────────────────────
    (r'\bkonjam\b',                   'slightly',        'konjam → slightly'),
    (r'\bromba\s+konjam\b',           'very slightly',   'romba konjam → very slightly'),
    (r'\bromba\b',                    'very',            'romba → very'),
    (r'\bkondre\b',                   'a little',        'kondre → a little'),
    (r'\bperiya\b',                   'large',           'periya → large'),
    (r'\bsinna\b',                    'small',           'sinna → small'),
    (r'\bnaeram\b',                   'time',            'naeram → time'),

    # ── Tamil consent / affirmation ─────────────────────────────────────────
    (r'\bsari[-,\s]+',                '',                'sari (filler) → remove'),
    (r'\bsariya\b',                   'correct',         'sariya → correct'),
    (r'\bille\b',                     'no',              'ille → no'),
    (r'\billai\b',                    'no',              'illai → no'),
    (r'\baam\b',                      'yes',             'aam → yes'),

    # ── Common medical Tanglish phrases ─────────────────────────────────────
    (r'\bsukam[-\s]?illa\b',          'no improvement',  'sukam-illa → no improvement'),
    (r'\bsukam[-\s]?iruku\b',         'feels better',    'sukam-iruku → feels better'),
    (r'\bvali[-\s]?iruku\b',          'has pain',        'vali-iruku → has pain'),
    (r'\bvali[-\s]?illa\b',           'no pain',         'vali-illa → no pain'),
    (r'\bkaichal\b',                  'fever',           'kaichal → fever'),
    (r'\bthalaivali\b',               'headache',        'thalaivali → headache'),
    (r'\bvayiru[-\s]?vali\b',         'stomach pain',    'vayiru-vali → stomach pain'),
    (r'\bmuchi[-\s]?pidi\b',          'shortness of breath', 'muchi-pidi → shortness of breath'),
    (r'\bokka[-\s]?matten\b',         'can not sit',     'okka-matten → can not sit'),
    (r'\bthookam[-\s]?illa\b',        'no sleep',        'thookam-illa → no sleep'),
    (r'\bsapida[-\s]?matten\b',       'not eating',      'sapida-matten → not eating'),

    # ── Duration markers ────────────────────────────────────────────────────
    (r'\bnal[-\s]?la[-\s]?orn\b',     'for one day',     'nalla-orn filler'),
    (r'\bnalaikku\b',                  'tomorrow',        'nalaikku → tomorrow'),
    (r'\bnaalaiku\b',                  'tomorrow',        'naalaiku → tomorrow'),
    (r'\bindha\s+naalu?\s+naal\b',    'these four days',  'indha naalu naal'),

    # ── Common filler cleanup ────────────────────────────────────────────────
    (r'\bapram\b',                    '',                'apram (filler) → remove'),
    (r'\bappram\b',                   '',                'appram → remove'),
    (r'\bumm+\b',                     '',                'umm → remove'),
    (r'\bahh*\b',                     '',                'ahh → remove'),
    (r'\benna\s+solra\b',             '',                'enna solra (filler)'),

    # ── Common Tamil medical abbreviations / synonyms ───────────────────────
    (r'\bSOS[-\s]?la\b',              'SOS',             'SOS-la → SOS'),
    (r'\bBD[-\s]?la\b',               'BD',              'BD-la → BD'),
    (r'\bTDS[-\s]?la\b',              'TDS',             'TDS-la → TDS'),
    (r'\bOD[-\s]?la\b',               'OD',              'OD-la → OD'),
]

# Compile all patterns once at import time for performance
_COMPILED_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(pattern, re.IGNORECASE), replacement)
    for pattern, replacement, _ in SUBSTITUTION_RULES
]

# Cleanup: collapse multiple spaces, fix punctuation spacing
_SPACE_CLEANUP = re.compile(r'\s{2,}')
_PUNCT_CLEANUP = re.compile(r'\s+([,\.;:])')


def normalize_tanglish(text: str) -> str:
    """
    Apply all Tanglish → English substitutions in sequence.

    Args:
        text: raw ASR transcript (may contain Tamil-English mixed words)

    Returns:
        Normalized English transcript
    """
    if not text:
        return text

    result = text

    for pattern, replacement in _COMPILED_RULES:
        result = pattern.sub(replacement, result)

    # Clean up leftover whitespace
    result = _SPACE_CLEANUP.sub(' ', result)
    result = _PUNCT_CLEANUP.sub(r'\1', result)
    result = result.strip()

    if result != text:
        logger.debug(f"Tanglish normalized: '{text[:80]}' → '{result[:80]}'")

    return result


def explain_normalizations(text: str) -> List[dict]:
    """
    Debug utility: return list of all substitutions applied to the text.
    Useful for testing and monitoring.
    """
    changes = []
    current = text
    for pattern, replacement, description in SUBSTITUTION_RULES:
        compiled = re.compile(pattern, re.IGNORECASE)
        matches = compiled.findall(current)
        if matches:
            new_text = compiled.sub(replacement, current)
            changes.append({
                "rule": description,
                "matches": matches,
                "before": current[:100],
                "after": new_text[:100],
            })
            current = new_text
    return changes
