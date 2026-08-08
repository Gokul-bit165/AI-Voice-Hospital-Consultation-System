"""
speech_rate.py — Adaptive Audio Buffer Manager (Priority 4).

Problem solved:
  Fixed 500ms audio chunk buffers are suboptimal:
    - Fast speakers get latency bottlenecks.
    - Slow speakers get truncated words / degraded WER due to insufficient context per chunk.

Solution:
  Estimates speaker speaking rate (words/sec) dynamically across turns.
  Automatically adjusts chunk buffer size:
    - Fast speaker (> 3.5 words/sec)  ➔ 300 ms buffer (ultra-low latency)
    - Normal speaker (2.0–3.5 words/sec) ➔ 500 ms buffer
    - Slow speaker (< 2.0 words/sec)  ➔ 700 ms buffer (high accuracy context)
"""
from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from typing import Deque

from backend.speech.config import speech_cfg

logger = logging.getLogger(__name__)


@dataclass
class SpeechRateMetrics:
    words_per_sec: float
    current_buffer_ms: int
    category: str  # "fast" | "normal" | "slow"


class AdaptiveAudioBuffer:
    """
    Estimates speaker rate and dynamically calculates optimal audio chunk buffer size.
    """

    def __init__(self, history_size: int = 5):
        self._rate_history: Deque[float] = deque(maxlen=history_size)
        self._current_buffer_ms: int = speech_cfg.WHISPER_CHUNK_MS

    def record_turn(self, word_count: int, duration_sec: float) -> SpeechRateMetrics:
        """
        Record a completed speech segment and update rate estimation.
        """
        if duration_sec > 0.2 and word_count > 0:
            wps = word_count / duration_sec
            self._rate_history.append(wps)

        avg_wps = (
            sum(self._rate_history) / len(self._rate_history)
            if self._rate_history else 2.5
        )

        # Dynamic buffer selection
        if avg_wps > 3.5:
            new_buffer_ms = speech_cfg.MIN_CHUNK_MS  # 300 ms
            category = "fast"
        elif avg_wps < 2.0:
            new_buffer_ms = speech_cfg.MAX_CHUNK_MS  # 700 ms
            category = "slow"
        else:
            new_buffer_ms = speech_cfg.WHISPER_CHUNK_MS  # 500 ms
            category = "normal"

        if new_buffer_ms != self._current_buffer_ms:
            logger.info(
                f"Adaptive buffer adjusted: {self._current_buffer_ms}ms ➔ {new_buffer_ms}ms "
                f"(rate: {avg_wps:.2f} wps, category: {category})"
            )
            self._current_buffer_ms = new_buffer_ms

        return SpeechRateMetrics(
            words_per_sec=round(avg_wps, 2),
            current_buffer_ms=self._current_buffer_ms,
            category=category,
        )

    @property
    def current_buffer_ms(self) -> int:
        return self._current_buffer_ms

    def reset(self) -> None:
        self._rate_history.clear()
        self._current_buffer_ms = speech_cfg.WHISPER_CHUNK_MS
