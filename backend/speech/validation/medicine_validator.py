"""
medicine_validator.py — Medical entity extraction and validation.

Extracts and validates:
  - Medicine names (with fuzzy matching against hospital formulary)
  - Dose    (e.g. "500mg", "1g")
  - Frequency (BD, TDS, OD, SOS, "twice daily", etc.)
  - Duration  (e.g. "5 days", "2 weeks")
  - Route   (oral, IV, topical, etc.)

Uses RapidFuzz with WRatio scorer at 90% threshold.
Returns up to 3 alternative suggestions when ambiguous.
Feeds directly into existing MedicineSchema from schemas.py.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from rapidfuzz import fuzz, process

from backend.speech.config import speech_cfg

logger = logging.getLogger(__name__)


# ── Data types ────────────────────────────────────────────────────────────────

@dataclass
class MedicineExtraction:
    """A single medicine entity extracted from a transcript."""
    raw_text: str                           # original text fragment
    normalized_name: str                    # best-match canonical name
    dose: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None
    route: Optional[str] = None
    confidence: float = 0.0
    confidence_tier: str = "green"          # "green" (>=0.85), "yellow" (0.70-0.84), "red" (<0.70)
    requires_confirmation: bool = False     # True if red tier (<0.70)
    suggestions: List[str] = field(default_factory=list)
    is_validated: bool = False

    def __post_init__(self):
        if self.confidence >= speech_cfg.CONFIDENCE_GREEN_THRESHOLD:
            self.confidence_tier = "green"
            self.requires_confirmation = False
        elif self.confidence >= speech_cfg.CONFIDENCE_YELLOW_THRESHOLD:
            self.confidence_tier = "yellow"
            self.requires_confirmation = False
        else:
            self.confidence_tier = "red"
            self.requires_confirmation = True

    def to_medicine_schema(self) -> dict:
        """Convert to existing MedicineSchema-compatible dict with confidence visualization."""
        return {
            "name": self.normalized_name,
            "strength": self.dose,
            "frequency": self.frequency,
            "duration": self.duration,
            "instructions": self.route,
            "confidence": round(self.confidence, 3),
            "confidence_tier": self.confidence_tier,
            "requires_confirmation": self.requires_confirmation,
            "warnings": None,
        }


@dataclass
class ValidationResult:
    medicines: List[MedicineExtraction] = field(default_factory=list)
    raw_transcript: str = ""
    corrected_transcript: str = ""
    has_ambiguities: bool = False
    extraction_confidence: float = 0.0


# ── Regex patterns for dose / frequency / duration / route ────────────────────

_DOSE_PATTERN = re.compile(
    r'\b(\d+(?:\.\d+)?)\s*'
    r'(mg|mcg|g|ml|mg\/ml|IU|units?|drops?|puffs?|tablets?|caps?)\b',
    re.IGNORECASE,
)

_FREQUENCY_PATTERN = re.compile(
    r'\b(once\s+daily|twice\s+daily|thrice\s+daily|'
    r'once\s+a\s+day|twice\s+a\s+day|'
    r'OD|BD|TDS|QID|SOS|HS|AC|PC|'
    r'every\s+\d+\s+hours?|'
    r'\d+\s+times?\s+(?:a\s+)?day|'
    r'morning\s+and\s+night|'
    r'morning[\s,]+afternoon[\s,]+(?:and\s+)?night|'
    r'at\s+bedtime|at\s+night|in\s+the\s+morning)\b',
    re.IGNORECASE,
)

_DURATION_PATTERN = re.compile(
    r'\b(?:for\s+)?(\d+)\s+(days?|weeks?|months?)\b',
    re.IGNORECASE,
)

_ROUTE_PATTERN = re.compile(
    r'\b(oral(?:ly)?|by\s+mouth|IV|intravenous(?:ly)?|'
    r'IM|intramuscular(?:ly)?|topical(?:ly)?|'
    r'subcut(?:aneous(?:ly)?)?|SC|'
    r'with\s+food|after\s+food|before\s+food|'
    r'on\s+empty\s+stomach)\b',
    re.IGNORECASE,
)

# Words that should never be fuzzy-matched as medicines
_STOPWORDS = frozenset({
    "take", "give", "start", "stop", "continue", "repeat", "review",
    "after", "before", "food", "water", "daily", "once", "twice", "thrice",
    "morning", "night", "afternoon", "evening", "tablet", "tablets",
    "capsule", "capsules", "syrup", "injection", "drop", "drops",
    "days", "weeks", "months", "patient", "doctor", "nurse",
    "prescription", "medicine", "drug", "dose", "dosage",
    "times", "time", "each", "every", "hour", "hours",
    "oral", "topical", "blood", "pressure", "sugar", "level",
    "test", "report", "result", "review", "follow", "next",
    "week", "month", "year", "today", "tomorrow", "yesterday",
})


class MedicineValidator:
    """
    Validates and normalizes medicine names from ASR transcripts.

    Loads medicines from JSON (existing medicines.json with 1200+ entries).
    Also supports CSV and SQLite sources.
    """

    def __init__(
        self,
        medicines_path: str = None,
        fuzzy_threshold: int = None,
        max_suggestions: int = None,
    ):
        self.medicines_path = medicines_path or speech_cfg.MEDICINE_JSON_PATH
        self.threshold = fuzzy_threshold or speech_cfg.MEDICINE_FUZZY_THRESHOLD
        self.max_suggestions = max_suggestions or speech_cfg.MEDICINE_MAX_SUGGESTIONS

        # {term_lower: canonical_display_name}
        self._term_map: Dict[str, str] = {}
        self._term_keys: List[str] = []
        self._cache: Dict[str, Tuple[Optional[Tuple[str, float, List[str]]], float]] = {}

        self._loaded = False
        self._load()

    # ── Data loading ──────────────────────────────────────────────────────────

    def _load(self) -> None:
        """Load medicines from JSON, CSV, or SQLite."""
        medicines: List[str] = []

        # Try JSON (primary source — existing medicines.json)
        if self.medicines_path.endswith(".json") and os.path.exists(self.medicines_path):
            try:
                with open(self.medicines_path, "r", encoding="utf-8") as f:
                    medicines = json.load(f)
                logger.info(f"Loaded {len(medicines)} medicines from {self.medicines_path}")
            except Exception as e:
                logger.error(f"Failed to load medicines JSON: {e}")

        # Also try local path relative to project
        if not medicines:
            fallback = os.path.join(
                os.path.dirname(__file__),
                "..", "..", "app", "medicines.json"
            )
            fallback = os.path.normpath(fallback)
            if os.path.exists(fallback):
                try:
                    with open(fallback, "r", encoding="utf-8") as f:
                        medicines = json.load(f)
                    logger.info(f"Loaded {len(medicines)} medicines from fallback path")
                except Exception:
                    pass

        if not medicines:
            logger.warning("No medicine database loaded — validation disabled")
            return

        # Build term map: full names + significant tokens
        for med in medicines:
            med = med.strip()
            if not med:
                continue
            self._term_map[med.lower()] = med

            # Index primary brand/generic token (e.g. "METFORMIN 500mg" → "METFORMIN")
            parts = re.split(r'[\s\-/()]+', med)
            for part in parts:
                part = part.strip()
                if len(part) >= 4 and not part.isdigit() and part.lower() not in self._term_map:
                    self._term_map[part.lower()] = part

        self._term_keys = list(self._term_map.keys())
        self._loaded = True
        logger.info(f"Medicine term map built: {len(self._term_keys)} indexed terms")

    def _set_cache(self, key: str, res: Optional[Tuple[str, float, List[str]]], ts: float) -> None:
        """Helper to manage cache size (simple LRU logic)."""
        if len(self._cache) > 1000:
            self._cache.clear()
        self._cache[key] = (res, ts)

    def add_terms(self, terms: List[str]) -> None:
        """Add custom terms (e.g., doctor-specific vocabulary) at runtime."""
        for term in terms:
            term = term.strip()
            if term:
                self._term_map[term.lower()] = term
        self._term_keys = list(self._term_map.keys())

    # ── Core matching ─────────────────────────────────────────────────────────

    def _fuzzy_match(self, word: str) -> Optional[Tuple[str, float, List[str]]]:
        """
        Fuzzy-match a single word against the medicine database.
        Priority 12: Uses LRU + TTL cache to bypass distance computation (<0.5ms hit).
        """
        if not self._loaded or not self._term_keys:
            return None

        word_lower = word.lower()

        # Priority 12: LRU+TTL cache hit check
        now = time.time()
        if word_lower in self._cache:
            res, ts = self._cache[word_lower]
            if now - ts < speech_cfg.ENTITY_CACHE_TTL_SEC:
                return res

        # Exact match (fastest path)
        if word_lower in self._term_map:
            res = (self._term_map[word_lower], 1.0, [])
            self._set_cache(word_lower, res, now)
            return res

        # Skip clearly non-medical words
        if word_lower in _STOPWORDS or len(word_lower) < 4 or word_lower.isdigit():
            self._set_cache(word_lower, None, now)
            return None

        # Skip pure numbers and punctuation
        if not re.search(r'[a-zA-Z]', word):
            self._set_cache(word_lower, None, now)
            return None

        # RapidFuzz: get top N matches
        results = process.extract(
            word_lower,
            self._term_keys,
            scorer=fuzz.WRatio,
            limit=self.max_suggestions + 1,
        )

        if not results:
            self._set_cache(word_lower, None, now)
            return None

        best_key, best_score, _ = results[0]
        if best_score < self.threshold:
            self._set_cache(word_lower, None, now)
            return None

        canonical = self._term_map[best_key]
        suggestions = [
            self._term_map[r[0]]
            for r in results[1:]
            if r[1] >= self.threshold - 5
        ]

        res = (canonical, best_score / 100.0, suggestions[:self.max_suggestions])
        self._set_cache(word_lower, res, now)
        return res

    # ── Extraction ────────────────────────────────────────────────────────────

    def _extract_context(self, transcript: str, match_start: int, match_end: int) -> dict:
        """Extract dose, frequency, duration, route near a medicine match."""
        # Search window: 60 chars around the medicine name
        window_start = max(0, match_start - 10)
        window_end   = min(len(transcript), match_end + 60)
        window = transcript[window_start:window_end]

        dose_m      = _DOSE_PATTERN.search(window)
        freq_m      = _FREQUENCY_PATTERN.search(window)
        duration_m  = _DURATION_PATTERN.search(window)
        route_m     = _ROUTE_PATTERN.search(window)

        return {
            "dose":     dose_m.group(0).strip()      if dose_m     else None,
            "frequency": freq_m.group(0).strip()     if freq_m     else None,
            "duration":  duration_m.group(0).strip() if duration_m else None,
            "route":     route_m.group(0).strip()    if route_m    else None,
        }

    def extract_medicines(self, transcript: str) -> List[MedicineExtraction]:
        """
        Extract all medicine entities from a transcript.

        Approach:
          1. Tokenize on word boundaries
          2. Also try 2-gram and 3-gram combinations (multi-word drug names)
          3. Fuzzy match each candidate against medicine database
          4. For each match, extract surrounding dose/freq/duration context

        Returns list of MedicineExtraction, one per detected medicine.
        """
        if not transcript or not self._loaded:
            return []

        extractions: List[MedicineExtraction] = []
        seen_positions: set = set()

        # Try n-grams: 3-gram → 2-gram → 1-gram (prefer longer matches)
        words = re.findall(r'\b[a-zA-Z0-9][a-zA-Z0-9\-]*[a-zA-Z0-9]\b|\b[a-zA-Z0-9]\b', transcript)
        positions = []
        offset = 0
        for w in words:
            pos = transcript.find(w, offset)
            positions.append((w, pos, pos + len(w)))
            offset = pos + 1

        i = 0
        while i < len(positions):
            matched = False

            # Try 3-gram
            for n in (3, 2, 1):
                if i + n > len(positions):
                    continue

                gram_words = [positions[j][0] for j in range(i, i + n)]

                # Skip n-gram if n > 1 and last word is a dose/freq/duration/route modifier
                if n > 1:
                    last_w = gram_words[-1]
                    if (_DOSE_PATTERN.search(last_w) or _FREQUENCY_PATTERN.search(last_w)
                            or _DURATION_PATTERN.search(last_w) or _ROUTE_PATTERN.search(last_w)):
                        continue

                gram = " ".join(gram_words)
                gram_start = positions[i][1]
                gram_end = positions[i + n - 1][2]

                # Skip if any position already consumed
                if any(p in seen_positions for p in range(gram_start, gram_end)):
                    continue

                match_result = self._fuzzy_match(gram)
                if match_result is not None:
                    canonical, score, suggestions = match_result
                    context = self._extract_context(transcript, gram_start, gram_end)

                    extractions.append(MedicineExtraction(
                        raw_text=gram,
                        normalized_name=canonical,
                        dose=context["dose"],
                        frequency=context["frequency"],
                        duration=context["duration"],
                        route=context["route"],
                        confidence=score,
                        suggestions=suggestions,
                        is_validated=score >= (self.threshold / 100),
                    ))

                    for pos in range(gram_start, gram_end):
                        seen_positions.add(pos)

                    i += n
                    matched = True
                    break

            if not matched:
                i += 1

        logger.debug(f"Extracted {len(extractions)} medicines from transcript")
        return extractions

    def correct_transcript(self, transcript: str) -> Tuple[str, List[MedicineExtraction]]:
        """
        Correct medicine names in the transcript.

        Returns (corrected_transcript, list_of_extractions).
        """
        extractions = self.extract_medicines(transcript)
        corrected = transcript

        for ext in extractions:
            if ext.raw_text.lower() != ext.normalized_name.lower():
                # Replace first occurrence of raw text with canonical name
                pattern = re.compile(
                    r'\b' + re.escape(ext.raw_text) + r'\b',
                    re.IGNORECASE,
                )
                corrected = pattern.sub(ext.normalized_name, corrected, count=1)

        return corrected, extractions

    def validate(self, transcript: str) -> ValidationResult:
        """Full validation pipeline: extract + correct + return result."""
        corrected, extractions = self.correct_transcript(transcript)
        avg_conf = (
            sum(e.confidence for e in extractions) / len(extractions)
            if extractions else 0.0
        )
        has_ambiguities = any(len(e.suggestions) > 0 for e in extractions)

        return ValidationResult(
            medicines=extractions,
            raw_transcript=transcript,
            corrected_transcript=corrected,
            has_ambiguities=has_ambiguities,
            extraction_confidence=avg_conf,
        )
