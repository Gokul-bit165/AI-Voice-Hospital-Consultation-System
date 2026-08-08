"""
overlap_detector.py — Overlapping speech detection using pyannote.audio.

Problem solved (from review):
  In a real OP room, doctor + patient + nurse often speak simultaneously.
  Sending overlapping speech to speaker verification → false rejections.
  → Detect overlap FIRST, skip verification for overlapping segments,
    but still send audio to ASR (doctor voice likely dominant).

Strategy:
  1. Primary: pyannote/overlapped-speech-detection pipeline
  2. Fallback: energy-based multi-speaker heuristic (no model required)

Integration point in pipeline:
  VAD → [this module] → if overlap → skip speaker verify → ASR
                      → if single  → speaker verify     → ASR
"""
from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass
from typing import List, Optional

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class OverlapResult:
    has_overlap: bool
    confidence: float           # 0-1, how confident we are overlap exists
    n_estimated_speakers: int   # rough estimate
    method: str                 # "pyannote" | "energy_heuristic"


class OverlapDetector:
    """
    Detects simultaneous speech from multiple speakers.

    Used BEFORE speaker verification to avoid false rejections when
    the doctor and patient/nurse speak at the same time.

    Thread-safe singleton.
    """

    _instance: Optional["OverlapDetector"] = None
    _init_lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._init_lock:
            if cls._instance is None:
                obj = super().__new__(cls)
                obj._initialized = False
                cls._instance = obj
        return cls._instance

    def __init__(
        self,
        model_dir: str = "/models/pyannote",
        overlap_threshold: float = 0.5,
        min_overlap_duration: float = 0.3,  # seconds
        use_gpu: bool = False,
    ):
        if self._initialized:
            return
        self.model_dir = model_dir
        self.overlap_threshold = overlap_threshold
        self.min_overlap_duration = min_overlap_duration
        self.use_gpu = use_gpu
        self._pipeline = None
        self._load_lock = threading.Lock()
        self._initialized = True
        logger.info("OverlapDetector initialized")

    def _load_pipeline(self) -> bool:
        """Lazy load pyannote overlapped-speech-detection pipeline."""
        with self._load_lock:
            if self._pipeline is not None:
                return True
            try:
                from pyannote.audio import Pipeline
                import torch

                # Try loading from local cache directory
                pipeline = Pipeline.from_pretrained(
                    "pyannote/overlapped-speech-detection",
                    cache_dir=self.model_dir,
                )

                device = "cuda" if self.use_gpu else "cpu"
                pipeline = pipeline.to(torch.device(device))
                self._pipeline = pipeline
                logger.info(f"Pyannote overlap detection pipeline loaded on {device}")
                return True

            except ImportError:
                logger.warning("pyannote.audio not installed — using energy heuristic fallback")
                return False
            except Exception as e:
                logger.warning(f"Could not load pyannote pipeline: {e} — using heuristic")
                return False

    # ── Energy-based fallback ─────────────────────────────────────────────────

    def _energy_heuristic(self, audio_np: np.ndarray, sr: int) -> OverlapResult:
        """
        Multi-band energy heuristic for overlap detection.

        Hypothesis: when multiple speakers overlap, the spectral energy
        distribution across frequency bands becomes more uniform, and the
        temporal envelope shows simultaneous peaks in multiple bands.

        This is a rough approximation — pyannote is far more accurate.
        """
        if len(audio_np) < sr * 0.2:  # need at least 200ms
            return OverlapResult(False, 0.0, 1, "energy_heuristic")

        try:
            n_fft = 512
            hop = 128
            n_frames = (len(audio_np) - n_fft) // hop

            if n_frames < 2:
                return OverlapResult(False, 0.0, 1, "energy_heuristic")

            # Compute STFT magnitude
            frames = np.array([
                np.abs(np.fft.rfft(
                    audio_np[i * hop: i * hop + n_fft] * np.hanning(n_fft)
                ))
                for i in range(n_frames)
            ])

            freq_bins = frames.shape[1]
            # Split into 3 broad bands: low (0-1kHz), mid (1-4kHz), high (4-8kHz)
            hz_per_bin = (sr / 2) / freq_bins
            low_end  = int(1000 / hz_per_bin)
            mid_end  = int(4000 / hz_per_bin)

            band_energies = np.array([
                frames[:, :low_end].mean(axis=1),
                frames[:, low_end:mid_end].mean(axis=1),
                frames[:, mid_end:].mean(axis=1),
            ])  # shape: (3, n_frames)

            # Normalize per band
            band_max = band_energies.max(axis=1, keepdims=True) + 1e-9
            band_norm = band_energies / band_max

            # Overlap signature: all bands simultaneously high
            # (single speaker concentrates energy in fewer bands)
            simultaneous_high = np.all(band_norm > 0.3, axis=0)
            overlap_ratio = float(np.mean(simultaneous_high))

            has_overlap = overlap_ratio > self.overlap_threshold
            n_speakers = 2 if has_overlap else 1

            return OverlapResult(
                has_overlap=has_overlap,
                confidence=overlap_ratio,
                n_estimated_speakers=n_speakers,
                method="energy_heuristic",
            )

        except Exception as e:
            logger.debug(f"Energy heuristic error: {e}")
            return OverlapResult(False, 0.0, 1, "energy_heuristic")

    # ── Public API ────────────────────────────────────────────────────────────

    def detect(self, audio_np: np.ndarray, sr: int = 16000) -> OverlapResult:
        """
        Detect overlapping speech in an audio segment.

        Args:
            audio_np: float32 mono audio
            sr: sample rate

        Returns:
            OverlapResult with overlap flag and confidence
        """
        if len(audio_np) < int(self.min_overlap_duration * sr):
            return OverlapResult(False, 0.0, 1, "too_short")

        loaded = self._load_pipeline()

        if loaded and self._pipeline is not None:
            try:
                import torch
                from pyannote.core import Segment
                from pyannote.audio import Audio

                tensor = torch.from_numpy(audio_np).unsqueeze(0)
                duration = len(audio_np) / sr

                # Create in-memory audio input for pyannote
                waveform = {"waveform": tensor, "sample_rate": sr}
                output = self._pipeline(waveform)

                overlap_duration = 0.0
                for segment, _, label in output.itertracks(yield_label=True):
                    overlap_duration += segment.duration

                overlap_ratio = overlap_duration / (duration + 1e-9)
                has_overlap = overlap_ratio > self.overlap_threshold

                return OverlapResult(
                    has_overlap=has_overlap,
                    confidence=min(1.0, overlap_ratio),
                    n_estimated_speakers=2 if has_overlap else 1,
                    method="pyannote",
                )

            except Exception as e:
                logger.warning(f"Pyannote inference error: {e} — using heuristic")

        return self._energy_heuristic(audio_np, sr)

    def detect_bytes(self, pcm_bytes: bytes, sr: int = 16000) -> OverlapResult:
        """Convenience: accept raw 16-bit PCM bytes."""
        audio_np = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        return self.detect(audio_np, sr)

    async def detect_async(self, audio_np: np.ndarray, sr: int = 16000) -> OverlapResult:
        """Async wrapper — runs in thread pool."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.detect, audio_np, sr)
