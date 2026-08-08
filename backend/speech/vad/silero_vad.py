"""
silero_vad.py — Silero Voice Activity Detection wrapper.

Features:
  - 30ms frame-level speech/silence classification
  - CPU inference (no VRAM cost)
  - Streaming-compatible: process chunks incrementally
  - Pause-merge logic for hospital dictation patterns:
      Doctor: "Continue..." <800ms pause> "...same dosage."
      → merged into ONE segment rather than split finals
  - Thread-safe singleton via module-level lock
"""
from __future__ import annotations

import asyncio
import logging
import time
import threading
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

# ── Data types ────────────────────────────────────────────────────────────────

@dataclass
class AudioSegment:
    """A contiguous speech segment extracted by VAD."""
    audio: np.ndarray          # float32, 16kHz mono
    start_sample: int
    end_sample: int
    is_speech: bool = True

    @property
    def duration_ms(self) -> float:
        return (self.end_sample - self.start_sample) / 16.0  # 16000 Hz → ms


@dataclass
class VADState:
    """Mutable streaming VAD state for a single session."""
    buffer: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.float32))
    speech_chunks: List[np.ndarray] = field(default_factory=list)
    is_speaking: bool = False
    silence_frames: int = 0
    speech_frames: int = 0
    last_speech_time: float = field(default_factory=time.time)
    segment_start_sample: int = 0
    total_samples: int = 0


# ── Silero VAD singleton ──────────────────────────────────────────────────────

class SileroVAD:
    """
    Silero VAD wrapper.

    Usage:
        vad = SileroVAD(threshold=0.5, frame_ms=30, sample_rate=16000)
        is_speech = vad.is_speech(frame_bytes)
        segments  = vad.segment_audio(long_audio_np)
    """

    _instance: Optional["SileroVAD"] = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
        return cls._instance

    def __init__(
        self,
        threshold: float = 0.50,
        frame_ms: int = 30,
        sample_rate: int = 16000,
        min_speech_ms: int = 250,
        max_silence_ms: int = 1500,
        merge_pause_ms: int = 800,
    ):
        if self._initialized:
            return
        self.threshold = threshold
        self.frame_ms = frame_ms
        self.sample_rate = sample_rate
        self.frame_size = int(sample_rate * frame_ms / 1000)  # samples per frame
        self.min_speech_frames = max(1, int(min_speech_ms / frame_ms))
        self.max_silence_frames = max(1, int(max_silence_ms / frame_ms))
        self.merge_pause_frames = max(1, int(merge_pause_ms / frame_ms))
        self._model = None
        self._model_utils = None
        self._load_lock = threading.Lock()
        self._initialized = True
        logger.info(
            f"SileroVAD initialized — threshold={threshold}, "
            f"frame={frame_ms}ms, sr={sample_rate}Hz"
        )

    def _load_model(self) -> None:
        """Lazy-load Silero VAD model from torch.hub (cached after first call)."""
        with self._load_lock:
            if self._model is not None:
                return
            try:
                import torch
                model, utils = torch.hub.load(
                    repo_or_dir="snakers4/silero-vad",
                    model="silero_vad",
                    force_reload=False,
                    onnx=False,
                    trust_repo=True,
                )
                model.eval()
                self._model = model
                self._model_utils = utils
                logger.info("Silero VAD model loaded successfully")
            except Exception as e:
                logger.error(f"Failed to load Silero VAD: {e}")
                # Fallback to amplitude-based VAD
                self._model = None

    def _amplitude_vad(self, frame_np: np.ndarray) -> float:
        """Fallback: normalized RMS as speech probability."""
        rms = float(np.sqrt(np.mean(frame_np.astype(np.float64) ** 2)))
        return min(1.0, rms / 0.05)  # 0.05 RMS ≈ typical speech level

    def is_speech(self, frame_bytes: bytes) -> Tuple[bool, float]:
        """
        Classify a single frame of raw PCM (16-bit LE) as speech or silence.

        Returns:
            (is_speech: bool, confidence: float)
        """
        if not frame_bytes or len(frame_bytes) < 2:
            return False, 0.0

        self._load_model()

        # Convert bytes → float32 [-1, 1]
        frame_np = np.frombuffer(frame_bytes, dtype=np.int16).astype(np.float32) / 32768.0

        if self._model is None:
            prob = self._amplitude_vad(frame_np)
            return prob > self.threshold, prob

        try:
            import torch
            tensor = torch.from_numpy(frame_np).unsqueeze(0)
            with torch.no_grad():
                prob = float(self._model(tensor, self.sample_rate).item())
            return prob > self.threshold, prob
        except Exception as e:
            logger.warning(f"VAD inference error: {e}, using amplitude fallback")
            prob = self._amplitude_vad(frame_np)
            return prob > self.threshold, prob

    def process_streaming(
        self,
        state: VADState,
        pcm_bytes: bytes,
    ) -> Tuple[List[np.ndarray], bool, bool]:
        """
        Feed a chunk of PCM into streaming VAD state machine.

        Returns:
            ready_segments: list of complete speech np arrays ready for ASR
            speech_started: True if this chunk triggered start-of-speech
            speech_ended:   True if this chunk triggered end-of-speech
        """
        if not pcm_bytes:
            return [], False, False

        chunk_np = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        ready_segments: List[np.ndarray] = []
        speech_started = False
        speech_ended = False

        # Process frame by frame
        i = 0
        while i + self.frame_size <= len(chunk_np):
            frame = chunk_np[i: i + self.frame_size]
            speech, prob = self.is_speech(
                (frame * 32768).astype(np.int16).tobytes()
            )
            state.total_samples += self.frame_size

            if speech:
                state.speech_frames += 1
                state.silence_frames = 0
                state.last_speech_time = time.time()

                if not state.is_speaking:
                    if state.speech_frames >= self.min_speech_frames:
                        state.is_speaking = True
                        state.segment_start_sample = state.total_samples - (
                            state.speech_frames * self.frame_size
                        )
                        speech_started = True
                        logger.debug("VAD: speech started")

                if state.is_speaking:
                    state.speech_chunks.append(frame)
            else:
                state.silence_frames += 1

                if state.is_speaking:
                    # Still buffering silence inside utterance
                    if state.silence_frames <= self.merge_pause_frames:
                        # Short pause — keep buffering (hospital dictation merge)
                        state.speech_chunks.append(frame)
                    elif state.silence_frames >= self.max_silence_frames:
                        # Long silence → end of utterance
                        state.is_speaking = False
                        state.speech_frames = 0
                        speech_ended = True

                        if state.speech_chunks:
                            segment = np.concatenate(state.speech_chunks)
                            ready_segments.append(segment)
                            logger.debug(
                                f"VAD: speech ended — "
                                f"{len(segment)/self.sample_rate:.2f}s segment ready"
                            )
                            state.speech_chunks = []

            i += self.frame_size

        return ready_segments, speech_started, speech_ended

    def segment_audio(self, audio_np: np.ndarray) -> List[AudioSegment]:
        """
        Segment a full audio array into speech regions (batch mode).
        Returns list of AudioSegment with start/end sample offsets.
        """
        self._load_model()
        segments = []

        if len(audio_np) < self.frame_size:
            return segments

        state = VADState()
        all_frames_silent = True

        for i in range(0, len(audio_np) - self.frame_size + 1, self.frame_size):
            frame = audio_np[i: i + self.frame_size]
            speech, _ = self.is_speech(
                (frame * 32768).astype(np.int16).tobytes()
            )

            if speech:
                all_frames_silent = False
                state.speech_frames += 1
                state.silence_frames = 0

                if not state.is_speaking:
                    if state.speech_frames >= self.min_speech_frames:
                        state.is_speaking = True
                        state.segment_start_sample = i
                        state.speech_chunks = [frame]
                else:
                    state.speech_chunks.append(frame)
            else:
                state.silence_frames += 1

                if state.is_speaking:
                    if state.silence_frames <= self.merge_pause_frames:
                        state.speech_chunks.append(frame)
                    elif state.silence_frames >= self.max_silence_frames:
                        state.is_speaking = False
                        state.speech_frames = 0

                        if state.speech_chunks:
                            segment_audio = np.concatenate(state.speech_chunks)
                            end_sample = state.segment_start_sample + len(segment_audio)
                            segments.append(AudioSegment(
                                audio=segment_audio,
                                start_sample=state.segment_start_sample,
                                end_sample=end_sample,
                            ))
                            state.speech_chunks = []

        # Flush any remaining speech at end of file
        if state.is_speaking and state.speech_chunks:
            segment_audio = np.concatenate(state.speech_chunks)
            end_sample = state.segment_start_sample + len(segment_audio)
            segments.append(AudioSegment(
                audio=segment_audio,
                start_sample=state.segment_start_sample,
                end_sample=end_sample,
            ))

        logger.info(f"VAD segmented {len(segments)} speech regions from {len(audio_np)/16000:.1f}s audio")
        return segments

    async def is_speech_async(self, frame_bytes: bytes) -> Tuple[bool, float]:
        """Async wrapper for VAD inference — runs in threadpool."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.is_speech, frame_bytes)

    def create_state(self) -> VADState:
        """Create a fresh streaming state for a new session."""
        return VADState()

    def reset_state(self, state: VADState) -> None:
        """Reset streaming state (e.g. after end-of-session)."""
        state.buffer = np.array([], dtype=np.float32)
        state.speech_chunks = []
        state.is_speaking = False
        state.silence_frames = 0
        state.speech_frames = 0
        state.last_speech_time = time.time()
        state.segment_start_sample = 0
        state.total_samples = 0
