"""
context_manager.py — Rolling medical conversation context.

Problem solved (from review — Problem 4):
  Doctor says "Continue..." later "...same dosage."
  Without context, the second fragment is ambiguous.
  With rolling context, Whisper knows "Metformin 500mg BD" was said earlier.

Strategy:
  - Keep last N transcript segments per session
  - Inject as Whisper initial_prompt (biases decoding)
  - Track extracted medicine names separately for even stronger biasing
  - Context is per-session (cleared when session ends)

Design:
  - Pure in-memory (no DB needed — context is ephemeral)
  - Thread-safe (asyncio lock)
  - Configurable max turns
"""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class ContextEntry:
    text: str
    confidence: float
    chunk_index: int
    medicines_mentioned: List[str] = field(default_factory=list)


class ConversationContext:
    """
    Rolling context window for a single consultation session.

    Maintains:
      - Recent transcript segments (last N turns)
      - Running set of medicines mentioned (for strong vocabulary biasing)
      - Current topic / complaint keywords

    Thread-safe via asyncio.Lock.
    """

    def __init__(self, session_id: str, max_turns: int = 10):
        self.session_id = session_id
        self.max_turns = max_turns
        self._history: Deque[ContextEntry] = deque(maxlen=max_turns)
        self._medicines_seen: set = set()
        self._lock = asyncio.Lock()

    async def add(
        self,
        text: str,
        confidence: float = 0.8,
        chunk_index: int = 0,
        medicines: Optional[List[str]] = None,
    ) -> None:
        """Add a new transcript segment to the context."""
        async with self._lock:
            entry = ContextEntry(
                text=text.strip(),
                confidence=confidence,
                chunk_index=chunk_index,
                medicines_mentioned=medicines or [],
            )
            self._history.append(entry)
            # Track all medicine names mentioned this session
            for med in (medicines or []):
                if med.strip():
                    self._medicines_seen.add(med.strip())

    async def get_whisper_context(self, max_chars: int = 448) -> str:
        """
        Build a compact rolling context string for Whisper initial_prompt.

        Strategy:
          - Use only high-confidence turns (>= 0.65)
          - Most recent turns first
          - Truncate to max_chars
        """
        async with self._lock:
            if not self._history:
                return ""

            high_conf = [
                e for e in self._history if e.confidence >= 0.65
            ]

            # Most recent last (Whisper reads left-to-right)
            texts = [e.text for e in high_conf]
            context = ". ".join(texts)

            if len(context) > max_chars:
                # Keep the tail (most recent)
                context = context[-max_chars:]
                # Don't start mid-word
                first_space = context.find(" ")
                if first_space > 0:
                    context = context[first_space:].strip()

            return context

    async def get_medicine_vocabulary(self) -> List[str]:
        """Return all medicine names mentioned this session — for prompt biasing."""
        async with self._lock:
            return sorted(self._medicines_seen)

    async def build_full_prompt(
        self,
        base_vocab: str = "",
        max_chars: int = 896,
    ) -> str:
        """
        Build complete Whisper initial_prompt combining:
          1. Session medicines (strongest biasing signal)
          2. Rolling transcript context
          3. Global vocabulary (base_vocab)

        Total capped at max_chars (≈ 224 Whisper tokens).
        """
        context_str = await self.get_whisper_context(max_chars // 2)
        meds = await self.get_medicine_vocabulary()

        parts = []

        # Session-specific medicines go FIRST (highest priority)
        if meds:
            meds_str = ", ".join(meds[:30])  # top 30 session medicines
            parts.append(meds_str)

        # Rolling context
        if context_str:
            parts.append(context_str)

        # Global vocab
        if base_vocab:
            parts.append(base_vocab)

        combined = "; ".join(parts)
        if len(combined) > max_chars:
            combined = combined[:max_chars].rsplit(" ", 1)[0]

        return combined

    async def get_full_transcript(self) -> str:
        """Return the complete session transcript so far."""
        async with self._lock:
            return " ".join(e.text for e in self._history)

    async def reset(self) -> None:
        """Clear all context (end of session)."""
        async with self._lock:
            self._history.clear()
            self._medicines_seen.clear()

    @property
    def turn_count(self) -> int:
        return len(self._history)


class ContextRegistry:
    """
    Global registry of per-session ConversationContext objects.
    Sessions are created on WebSocket connect and destroyed on disconnect.
    """

    def __init__(self, max_turns: int = 10):
        self.max_turns = max_turns
        self._sessions: Dict[str, ConversationContext] = {}
        self._lock = asyncio.Lock()

    async def get_or_create(self, session_id: str) -> ConversationContext:
        """Get existing context or create a new one."""
        async with self._lock:
            if session_id not in self._sessions:
                self._sessions[session_id] = ConversationContext(
                    session_id=session_id,
                    max_turns=self.max_turns,
                )
                logger.debug(f"Context created for session={session_id}")
            return self._sessions[session_id]

    async def destroy(self, session_id: str) -> None:
        """Remove and reset a session context."""
        async with self._lock:
            ctx = self._sessions.pop(session_id, None)
            if ctx:
                await ctx.reset()
                logger.debug(f"Context destroyed for session={session_id}")

    async def active_sessions(self) -> List[str]:
        async with self._lock:
            return list(self._sessions.keys())

    @property
    def session_count(self) -> int:
        return len(self._sessions)


# Global registry — import this in pipeline and WebSocket handler
context_registry = ContextRegistry(max_turns=10)
