"""
self_learning.py — Self-Learning Doctor-Specific Correction Engine (Priority 5).

Problem solved:
  Generic medical correctors don't learn from doctor corrections.
  If a doctor manually changes "Metfomin" to "Metformin" or "Crocin" to "PCM",
  the AI should learn this preference and never make the same error again for that doctor.

Solution:
  Maintains a doctor-specific correction database in SQLite (`doctor_corrections` table).
  Every manual correction submitted by a doctor is stored with usage counts and timestamps.
  Applied in post-processing BEFORE rule-based or LLM passes.
"""
from __future__ import annotations

import logging
from typing import Dict, Optional

from backend.speech.config import speech_cfg
from backend.speech.models.speech_db import (
    add_doctor_correction, get_doctor_corrections
)

logger = logging.getLogger(__name__)


class SelfLearningCorrectionEngine:
    """
    Doctor-specific learned correction engine.

    Usage:
        engine = SelfLearningCorrectionEngine(db_path, doctor_id="doc-123")
        engine.learn("Metfomin", "Metformin")
        corrected = engine.apply("patient has Metfomin")
        # -> "patient has Metformin"
    """

    def __init__(self, db_path: str, doctor_id: Optional[str] = None):
        self.db_path = db_path
        self.doctor_id = doctor_id
        self._cache: Optional[Dict[str, str]] = None

    def _get_rules(self) -> Dict[str, str]:
        if not self.doctor_id:
            return {}
        if self._cache is None:
            self._cache = get_doctor_corrections(self.db_path, self.doctor_id)
        return self._cache

    def invalidate_cache(self) -> None:
        self._cache = None

    def learn(self, wrong_text: str, corrected_text: str) -> bool:
        """
        Record a doctor's manual correction.
        """
        if not self.doctor_id or not wrong_text or not corrected_text:
            return False

        add_doctor_correction(self.db_path, self.doctor_id, wrong_text, corrected_text)
        self.invalidate_cache()
        logger.info(
            f"Self-learning rule learned for doctor={self.doctor_id}: "
            f"'{wrong_text}' ➔ '{corrected_text}'"
        )
        return True

    def apply(self, text: str) -> str:
        """
        Apply all learned corrections for this doctor to the transcript.
        """
        if not text or not self.doctor_id:
            return text

        rules = self._get_rules()
        if not rules:
            return text

        result = text
        for wrong, correct in rules.items():
            if wrong in result.lower():
                import re
                pattern = re.compile(re.escape(wrong), re.IGNORECASE)
                result = pattern.sub(correct, result)

        if result != text:
            logger.debug(f"Self-learning applied: '{text[:60]}' ➔ '{result[:60]}'")

        return result
