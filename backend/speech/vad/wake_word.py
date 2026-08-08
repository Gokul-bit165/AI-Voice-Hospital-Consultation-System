"""
wake_word.py — Lightweight wake-word / command-word detector.

Strategy: No separate wake-word model needed.
After VAD confirms speech, run a fast Whisper tiny decode or
fuzzy keyword match on the first segment.

Wake words activate / deactivate the listening session:
  START: "consultation started", "start listening", "hello doctor", ...
  STOP:  "generate prescription", "stop listening", "end consultation", ...

This module is intentionally lightweight — the real ASR (Whisper large)
is only engaged AFTER wake-word activation.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import Enum, auto
from typing import List, Optional

from rapidfuzz import fuzz

logger = logging.getLogger(__name__)


# ── Types ─────────────────────────────────────────────────────────────────────

class WakeWordEvent(Enum):
    START = auto()
    STOP  = auto()
    NONE  = auto()


@dataclass
class WakeWordResult:
    event: WakeWordEvent
    matched_phrase: Optional[str] = None
    confidence: float = 0.0


# ── Detector ──────────────────────────────────────────────────────────────────

class WakeWordDetector:
    """
    Fuzzy keyword detector for optional session start/stop phrases.
    Can be bypassed entirely when UI-driven button controls (Start Consultation / Generate Prescription) are used.
    """

    def __init__(
        self,
        start_phrases: List[str],
        stop_phrases: List[str],
        match_threshold: float = 72.0,   # lower = more permissive
        enabled: bool = False,
    ):
        self.start_phrases = [p.lower().strip() for p in start_phrases]
        self.stop_phrases  = [p.lower().strip() for p in stop_phrases]
        self.threshold = match_threshold
        self.enabled = enabled
        self._active = not enabled  # If disabled, active by default (UI control mode)
        logger.info(
            f"WakeWordDetector ready — enabled={enabled}, active={self._active}, "
            f"threshold={match_threshold}"
        )

    @property
    def is_active(self) -> bool:
        return self._active

    def _normalise(self, text: str) -> str:
        """Strip punctuation, lowercase, collapse whitespace."""
        text = text.lower()
        text = re.sub(r"[^\w\s]", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def _best_match(self, text: str, phrases: List[str]) -> tuple[float, str]:
        """Return (best_score, best_phrase) using token_set_ratio for word-order robustness."""
        best_score = 0.0
        best_phrase = ""
        for phrase in phrases:
            score = fuzz.token_set_ratio(text, phrase)
            if score > best_score:
                best_score = score
                best_phrase = phrase
        return best_score, best_phrase

    def detect(self, transcript_fragment: str) -> WakeWordResult:
        """
        Check a short transcript fragment for start / stop wake words.

        Args:
            transcript_fragment: raw ASR output from a short audio segment.

        Returns:
            WakeWordResult with event type and confidence.
        """
        if not transcript_fragment:
            return WakeWordResult(WakeWordEvent.NONE)

        text = self._normalise(transcript_fragment)

        # Check STOP first (higher priority — doctor may say stop mid-sentence)
        stop_score, stop_phrase = self._best_match(text, self.stop_phrases)
        if stop_score >= self.threshold:
            self._active = False
            logger.info(f"WakeWord STOP: '{stop_phrase}' ({stop_score:.0f}%)")
            return WakeWordResult(WakeWordEvent.STOP, stop_phrase, stop_score / 100)

        # Check START
        start_score, start_phrase = self._best_match(text, self.start_phrases)
        if start_score >= self.threshold:
            self._active = True
            logger.info(f"WakeWord START: '{start_phrase}' ({start_score:.0f}%)")
            return WakeWordResult(WakeWordEvent.START, start_phrase, start_score / 100)

        return WakeWordResult(WakeWordEvent.NONE)

    def force_activate(self) -> None:
        """Manually activate (e.g. when doctor clicks 'Start' in UI)."""
        self._active = True

    def force_deactivate(self) -> None:
        """Manually deactivate."""
        self._active = False

    def is_stop_command(self, text: str) -> bool:
        """Quick check without changing state — useful for mid-stream filtering."""
        score, _ = self._best_match(self._normalise(text), self.stop_phrases)
        return score >= self.threshold

    def is_start_command(self, text: str) -> bool:
        score, _ = self._best_match(self._normalise(text), self.start_phrases)
        return score >= self.threshold
