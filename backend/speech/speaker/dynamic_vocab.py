"""
dynamic_vocab.py — Doctor-specific vocabulary learning system.

Problem solved (from review):
  Different doctors use different shorthand for the same medicine:
    Dr. A: "Crocin"   Dr. B: "PCM"   Dr. C: "Paracetamol"
  Static vocabulary doesn't capture these preferences.

Solution:
  - Track every medicine term confirmed in a final transcript
  - Weight terms by frequency + recency per doctor
  - Inject top-N terms as Whisper initial_prompt prefix
  - Automatically prune stale terms (not used in N days)

Storage: SQLite doctor_vocab table (speech.db, NOT PostgreSQL).
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Dict, List, Optional

from backend.speech.models.speech_db import (
    add_vocab_term, get_vocab_terms, prune_old_vocab
)

logger = logging.getLogger(__name__)


class DynamicVocabulary:
    """
    Per-doctor adaptive vocabulary for ASR prompt injection.

    Usage:
        vocab = DynamicVocabulary(db_path, doctor_id)
        prompt = vocab.build_whisper_prompt(base_terms)
        vocab.record_terms(["Metformin", "HbA1c"], session_id)
    """

    def __init__(
        self,
        db_path: str,
        doctor_id: str,
        max_terms: int = 200,
        decay_days: int = 30,
        top_n_for_prompt: int = 30,
    ):
        self.db_path = db_path
        self.doctor_id = doctor_id
        self.max_terms = max_terms
        self.decay_days = decay_days
        self.top_n = top_n_for_prompt
        self._cache: Optional[Dict[str, str]] = None   # {term_lower: canonical}

    # ── Cache management ──────────────────────────────────────────────────────

    def _get_terms(self) -> Dict[str, str]:
        """Load from DB with in-memory cache."""
        if self._cache is None:
            self._cache = get_vocab_terms(self.db_path, self.doctor_id)
        return self._cache

    def invalidate_cache(self) -> None:
        self._cache = None

    # ── Public API ────────────────────────────────────────────────────────────

    def record_terms(self, terms: List[str]) -> None:
        """
        Record confirmed medicine/medical terms into this doctor's vocabulary.
        Called after a final transcript is validated.

        Args:
            terms: list of canonical medical terms (e.g. ["Metformin 500mg", "BD"])
        """
        for term in terms:
            term = term.strip()
            if not term or len(term) < 2:
                continue
            # Store both full term and first word (brand/generic name)
            canonical = term
            add_vocab_term(self.db_path, self.doctor_id, term.lower(), canonical)

            # Also index the first significant word
            first_word = term.split()[0]
            if len(first_word) >= 3 and first_word.lower() != term.lower():
                add_vocab_term(self.db_path, self.doctor_id, first_word.lower(), first_word)

        self.invalidate_cache()

    def get_top_terms(self, n: Optional[int] = None) -> List[str]:
        """Return top-N canonical terms for this doctor (most frequent first)."""
        terms = self._get_terms()
        limit = n or self.top_n
        return list(terms.values())[:limit]

    def build_whisper_prompt(self, base_terms: List[str]) -> str:
        """
        Build the Whisper initial_prompt string combining:
          1. Doctor's personal top terms (most frequent first)
          2. Global hospital medicine list (base_terms)

        Whisper uses this as a transcript "hint" — it biases
        the decoding toward these vocabulary items.

        Total prompt is capped at 224 tokens (~900 chars for Whisper).
        """
        doctor_terms = self.get_top_terms(self.top_n)

        # Merge: doctor-specific first (higher weight), then base
        seen = set()
        merged = []
        for t in doctor_terms + base_terms:
            tl = t.lower()
            if tl not in seen and t:
                seen.add(tl)
                merged.append(t)

        # Build prompt string, cap at ~900 chars
        prompt = ", ".join(merged)
        if len(prompt) > 900:
            prompt = prompt[:900].rsplit(",", 1)[0]

        return prompt

    def is_known_term(self, word: str) -> bool:
        """Check if a word is in this doctor's vocabulary."""
        terms = self._get_terms()
        return word.lower() in terms

    def get_canonical(self, word: str) -> Optional[str]:
        """Return canonical form of a term if known."""
        terms = self._get_terms()
        return terms.get(word.lower())

    def prune(self) -> int:
        """Remove terms unused for decay_days. Returns count pruned."""
        pruned = prune_old_vocab(self.db_path, self.decay_days)
        self.invalidate_cache()
        if pruned:
            logger.info(f"Pruned {pruned} stale vocab terms for doctor={self.doctor_id}")
        return pruned

    def stats(self) -> dict:
        terms = self._get_terms()
        return {
            "doctor_id": self.doctor_id,
            "total_terms": len(terms),
            "top_5": list(terms.values())[:5],
        }


class VocabularyRegistry:
    """
    Registry of DynamicVocabulary instances, one per doctor.
    Caches instances in memory for fast repeated access.
    """

    def __init__(self, db_path: str, max_terms: int = 200, decay_days: int = 30):
        self.db_path = db_path
        self.max_terms = max_terms
        self.decay_days = decay_days
        self._registry: Dict[str, DynamicVocabulary] = {}

    def get(self, doctor_id: str) -> DynamicVocabulary:
        if doctor_id not in self._registry:
            self._registry[doctor_id] = DynamicVocabulary(
                db_path=self.db_path,
                doctor_id=doctor_id,
                max_terms=self.max_terms,
                decay_days=self.decay_days,
            )
        return self._registry[doctor_id]

    def prune_all(self) -> Dict[str, int]:
        """Prune stale terms for all registered doctors."""
        results = {}
        for doctor_id, vocab in self._registry.items():
            results[doctor_id] = vocab.prune()
        return results
