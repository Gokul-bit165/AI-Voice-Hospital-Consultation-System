"""
base.py — Abstract SpeechEngine interface.

All ASR engines (Whisper, Qwen, future models) implement this ABC.
Switching engines requires only a config change: ASR_ENGINE=qwen.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class WordTimestamp:
    word: str
    start: float       # seconds from chunk start
    end: float
    probability: float


@dataclass
class TranscribeResult:
    """Unified output from any ASR engine."""
    text: str                               # raw transcript
    language: str = "en"
    confidence: float = 0.0                 # mean segment log-prob → [0,1]
    is_partial: bool = False                # True = streaming partial
    words: List[WordTimestamp] = field(default_factory=list)
    segments: List[dict] = field(default_factory=list)
    engine: str = "unknown"
    audio_duration_sec: float = 0.0
    processing_time_sec: float = 0.0

    @property
    def rtf(self) -> float:
        """Real-Time Factor: processing / duration. <1.0 is real-time capable."""
        if self.audio_duration_sec <= 0:
            return 0.0
        return self.processing_time_sec / self.audio_duration_sec

    @property
    def needs_redecode(self) -> bool:
        """True when confidence is low enough to warrant a higher-beam retry."""
        return self.confidence < 0.70

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "language": self.language,
            "confidence": round(self.confidence, 3),
            "is_partial": self.is_partial,
            "engine": self.engine,
            "rtf": round(self.rtf, 3),
            "audio_duration_sec": round(self.audio_duration_sec, 3),
            "processing_time_sec": round(self.processing_time_sec, 3),
        }


class SpeechEngine(ABC):
    """
    Abstract base class for all ASR engines.

    Concrete implementations: WhisperEngine, QwenEngine.
    """

    @abstractmethod
    async def transcribe(
        self,
        audio_np: "np.ndarray",     # float32, 16kHz mono
        context: str = "",           # rolling context (previous segments)
        initial_prompt: str = "",    # vocabulary/hint prefix
        language: str = "en",
        beam_size: Optional[int] = None,
    ) -> TranscribeResult:
        """Transcribe a numpy audio array. Returns TranscribeResult."""
        ...

    @abstractmethod
    async def transcribe_streaming(
        self,
        audio_np: "np.ndarray",
        context: str = "",
        initial_prompt: str = "",
    ) -> TranscribeResult:
        """
        Streaming-optimized transcription returning partial result.
        May use smaller beam size for speed.
        """
        ...

    @abstractmethod
    async def warmup(self) -> None:
        """
        Pre-load model and run a blank audio pass to JIT-compile CUDA kernels.
        Call on service startup before the first real request.
        """
        ...

    @property
    @abstractmethod
    def engine_name(self) -> str:
        """Identifier string: 'whisper', 'qwen', etc."""
        ...

    @property
    @abstractmethod
    def is_ready(self) -> bool:
        """True when model is loaded and ready."""
        ...
