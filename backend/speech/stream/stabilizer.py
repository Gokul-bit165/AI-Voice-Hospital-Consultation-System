"""
stabilizer.py — Streaming Transcript Stabilization Layer (Priority 2).

Problem solved:
  Raw streaming ASR partials flicker and rewrite previously spoken words as new audio arrives.
  This causes UI cursor jitter and poor user experience (like dictating into an unstable text box).

Solution:
  Maintains two outputs:
    1. `stable_prefix` — Words that have appeared consistently across N consecutive partial updates.
       These are permanently committed and will never change.
    2. `unstable_tail` — The remaining trailing words that may still be revised by Whisper.

Uses a Longest Common Prefix (LCP) algorithm on word tokens across a sliding window of updates.
Matches Google Docs Voice Typing behavior.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Tuple

logger = logging.getLogger(__name__)


@dataclass
class StabilizedTranscript:
    stable_prefix: str    # committed text — never changes
    unstable_tail: str    # candidate tail — may flicker until stabilized
    full_text: str        # combined stable + unstable
    is_committed: bool    # True if new words were added to stable_prefix this step

    def to_dict(self) -> dict:
        return {
            "stable_prefix": self.stable_prefix,
            "unstable_tail": self.unstable_tail,
            "full_text": self.full_text,
            "is_committed": self.is_committed,
        }


class StreamingTranscriptStabilizer:
    """
    Stabilizes real-time streaming transcripts using token prefix agreement.

    Usage:
        stabilizer = StreamingTranscriptStabilizer(min_agreement_count=2)
        res = stabilizer.update("Patient has fever and cough")
        # res.stable_prefix -> "Patient has"
        # res.unstable_tail  -> "fever and cough"
    """

    def __init__(self, min_agreement_count: int = 2):
        self.min_agreement = min_agreement_count
        self._committed_words: List[str] = []
        self._history: List[List[str]] = []  # recent partial token lists

    def update(self, partial_text: str) -> StabilizedTranscript:
        """
        Process a new streaming partial transcript and return stabilized prefix + tail.
        """
        clean_text = partial_text.strip()
        if not clean_text:
            return StabilizedTranscript(
                stable_prefix=" ".join(self._committed_words),
                unstable_tail="",
                full_text=" ".join(self._committed_words),
                is_committed=False,
            )

        current_words = clean_text.split()

        # Strip any words we've already committed from the input
        uncommitted_current = current_words[len(self._committed_words):]

        if not uncommitted_current:
            return StabilizedTranscript(
                stable_prefix=" ".join(self._committed_words),
                unstable_tail="",
                full_text=" ".join(self._committed_words),
                is_committed=False,
            )

        self._history.append(uncommitted_current)
        if len(self._history) > 4:
            self._history.pop(0)

        # Compute longest common prefix across the history
        newly_committed = []
        if len(self._history) >= self.min_agreement:
            lcp = self._compute_lcp(self._history)
            if lcp:
                newly_committed = lcp
                self._committed_words.extend(newly_committed)
                # Clear history past common prefix
                self._history = [
                    h[len(newly_committed):] for h in self._history
                ]

        stable_str = " ".join(self._committed_words)
        unstable_str = " ".join(uncommitted_current[len(newly_committed):])
        full_str = f"{stable_str} {unstable_str}".strip()

        return StabilizedTranscript(
            stable_prefix=stable_str,
            unstable_tail=unstable_str,
            full_text=full_str,
            is_committed=len(newly_committed) > 0,
        )

    def finalize(self, final_text: str) -> StabilizedTranscript:
        """
        Called when a VAD segment finishes (Final event).
        Commits all remaining words.
        """
        clean = final_text.strip()
        self._committed_words = clean.split() if clean else self._committed_words
        self._history.clear()
        full_str = " ".join(self._committed_words)
        return StabilizedTranscript(
            stable_prefix=full_str,
            unstable_tail="",
            full_text=full_str,
            is_committed=True,
        )

    def reset(self) -> None:
        """Reset stabilizer for a new consultation session."""
        self._committed_words.clear()
        self._history.clear()

    @staticmethod
    def _compute_lcp(sequences: List[List[str]]) -> List[str]:
        """Find longest common word prefix across a list of word token lists."""
        if not sequences:
            return []

        min_len = min(len(s) for s in sequences)
        lcp = []
        for i in range(min_len):
            first_word = sequences[0][i].lower()
            if all(s[i].lower() == first_word for s in sequences[1:]):
                lcp.append(sequences[0][i])
            else:
                break
        return lcp
