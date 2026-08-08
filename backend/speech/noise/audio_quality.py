"""
audio_quality.py — Audio quality monitor for the speech pipeline.

Detects and warns about microphone/environment issues BEFORE sending
audio to the ASR model. This prevents users blaming the AI for mic problems.

Monitored metrics:
  - Clipping detection (amplitude saturation)
  - Signal-to-Noise Ratio (SNR)
  - RMS signal level (too quiet / too loud)
  - Packet loss detection (silent gaps in expected-audio stream)
  - DC offset (cheap microphone defect)
  - Spectral flatness (noise vs tonal signal quality)
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import List, Optional

import numpy as np

logger = logging.getLogger(__name__)


class QualityIssue(Enum):
    CLIPPING         = auto()   # signal saturated at ±1.0
    TOO_QUIET        = auto()   # RMS below threshold
    TOO_LOUD         = auto()   # RMS near clipping but not clipped
    LOW_SNR          = auto()   # SNR below warning threshold
    DC_OFFSET        = auto()   # microphone DC bias detected
    PACKET_LOSS      = auto()   # silent gap where audio expected
    HIGH_NOISE_FLOOR = auto()   # continuous background noise too loud
    ECHO             = auto()   # echo / room reverb detected


@dataclass
class AudioQualityReport:
    """Quality analysis result for a single audio chunk."""
    rms_db: float                        = -60.0
    peak_db: float                       = -60.0
    snr_db: float                        = 99.0
    noise_floor_db: float                = -60.0
    clipping_ratio: float                = 0.0   # fraction of clipped samples
    dc_offset: float                     = 0.0
    spectral_flatness: float             = 0.0   # 0=tonal, 1=white noise
    issues: List[QualityIssue]           = field(default_factory=list)
    is_acceptable: bool                  = True
    warnings: List[str]                  = field(default_factory=list)
    health_score: int                    = 100   # 0-100 score (Priority 9)
    health_band: str                     = "Excellent"  # "Excellent" | "Good" | "Fair" | "Poor"
    recommendations: List[str]          = field(default_factory=list)

    def calculate_score(self) -> None:
        """Compute 0-100 unified Audio Health Score (Priority 9)."""
        score = 100

        # Deductions
        if self.clipping_ratio > 0.001:
            score -= 30
            self.recommendations.append("Reduce microphone gain or back away slightly")
        if self.rms_db < -50.0:
            score -= 25
            self.recommendations.append("Move microphone 5cm closer to mouth")
        if self.snr_db < 15.0 and self.rms_db > -50.0:
            score -= 20
            self.recommendations.append("Turn off room fans / background noise sources")
        if abs(self.dc_offset) > 0.05:
            score -= 15
            self.recommendations.append("Check microphone cable / connection")

        self.health_score = max(0, min(100, score))

        if self.health_score >= 90:
            self.health_band = "Excellent"
        elif self.health_score >= 75:
            self.health_band = "Good"
        elif self.health_score >= 50:
            self.health_band = "Fair"
        else:
            self.health_band = "Poor"

    @property
    def has_issues(self) -> bool:
        return len(self.issues) > 0

    def to_dict(self) -> dict:
        self.calculate_score()
        return {
            "rms_db": round(self.rms_db, 1),
            "peak_db": round(self.peak_db, 1),
            "snr_db": round(self.snr_db, 1),
            "noise_floor_db": round(self.noise_floor_db, 1),
            "clipping_ratio": round(self.clipping_ratio, 4),
            "dc_offset": round(self.dc_offset, 4),
            "spectral_flatness": round(self.spectral_flatness, 3),
            "health_score": self.health_score,
            "health_band": self.health_band,
            "recommendations": self.recommendations,
            "issues": [i.name for i in self.issues],
            "is_acceptable": self.is_acceptable,
            "warnings": self.warnings,
        }


class AudioQualityMonitor:
    """
    Analyses audio chunks for quality issues before ASR processing.

    Usage:
        monitor = AudioQualityMonitor()
        report  = monitor.analyse(audio_np, sr=16000)
        if not report.is_acceptable:
            # warn user about microphone issue
    """

    def __init__(
        self,
        clipping_threshold: float = 0.95,
        snr_warn_db: float = 15.0,
        min_rms_db: float = -50.0,
        max_rms_db: float = -5.0,
        dc_offset_threshold: float = 0.05,
        noise_floor_estimation_ms: float = 100.0,
    ):
        self.clipping_threshold = clipping_threshold
        self.snr_warn_db = snr_warn_db
        self.min_rms_db = min_rms_db
        self.max_rms_db = max_rms_db
        self.dc_offset_threshold = dc_offset_threshold
        self.noise_floor_ms = noise_floor_estimation_ms

        # Rolling noise floor tracker (exponential moving average)
        self._noise_floor_db: float = -60.0
        self._alpha: float = 0.05  # EMA smoothing factor

        # Packet loss tracker
        self._last_audio_time: Optional[float] = None
        self._expected_chunk_ms: float = 500.0  # pipeline chunk size

    # ── Core analysis ─────────────────────────────────────────────────────────

    def analyse(self, audio_np: np.ndarray, sr: int = 16000) -> AudioQualityReport:
        """
        Analyse a float32 audio array for quality issues.

        Args:
            audio_np: float32 mono, range [-1, 1]
            sr: sample rate in Hz

        Returns:
            AudioQualityReport with metrics and issue list
        """
        report = AudioQualityReport()
        issues: List[QualityIssue] = []
        warnings: List[str] = []

        if len(audio_np) == 0:
            report.issues = [QualityIssue.TOO_QUIET]
            report.is_acceptable = False
            return report

        audio = audio_np.astype(np.float64)

        # ── Peak / clipping (computed on raw signal) ──────────────────────────
        raw_clip_ratio = float(np.mean(np.abs(audio) >= self.clipping_threshold))
        report.clipping_ratio = raw_clip_ratio
        if raw_clip_ratio > 0.001:
            issues.append(QualityIssue.CLIPPING)
            warnings.append(f"Audio clipping detected ({raw_clip_ratio:.1%} samples saturated) — lower mic gain")

        # ── DC offset ─────────────────────────────────────────────────────────
        dc = float(np.mean(audio))
        report.dc_offset = dc
        if abs(dc) > self.dc_offset_threshold:
            issues.append(QualityIssue.DC_OFFSET)
            warnings.append(f"DC offset detected ({dc:+.3f}) — check microphone connection")
            audio = audio - dc  # remove offset for RMS analysis

        # ── RMS level ─────────────────────────────────────────────────────────
        rms = float(np.sqrt(np.mean(audio ** 2) + 1e-9))
        rms_db = 20.0 * np.log10(rms + 1e-9)
        report.rms_db = rms_db

        if rms_db < self.min_rms_db:
            issues.append(QualityIssue.TOO_QUIET)
            warnings.append(f"Signal too quiet ({rms_db:.1f} dB) — move microphone closer")

        # ── Peak / clipping ───────────────────────────────────────────────────
        peak = float(np.max(np.abs(audio)))
        peak_db = 20.0 * np.log10(peak + 1e-9)
        report.peak_db = peak_db

        clipping_ratio = float(np.mean(np.abs(audio) > self.clipping_threshold))
        report.clipping_ratio = clipping_ratio

        if clipping_ratio > 0.001:  # > 0.1% samples clipped
            issues.append(QualityIssue.CLIPPING)
            pct = clipping_ratio * 100
            warnings.append(f"Audio clipping detected ({pct:.1f}% samples) — reduce microphone gain")
        elif rms_db > self.max_rms_db:
            issues.append(QualityIssue.TOO_LOUD)
            warnings.append(f"Signal very loud ({rms_db:.1f} dB) — risk of clipping")

        # ── Noise floor estimation (first N ms = assumed noise-only) ──────────
        noise_samples = min(int(self.noise_floor_ms / 1000 * sr), len(audio) // 4)
        if noise_samples > 0:
            noise_segment = audio[:noise_samples]
            noise_rms = float(np.sqrt(np.mean(noise_segment ** 2) + 1e-9))
            noise_db = 20.0 * np.log10(noise_rms + 1e-9)
            # EMA update for rolling noise floor
            self._noise_floor_db = (
                self._alpha * noise_db + (1 - self._alpha) * self._noise_floor_db
            )
        report.noise_floor_db = self._noise_floor_db

        # ── SNR estimate ──────────────────────────────────────────────────────
        snr_db = rms_db - self._noise_floor_db
        report.snr_db = snr_db

        if snr_db < self.snr_warn_db and rms_db > self.min_rms_db:
            issues.append(QualityIssue.LOW_SNR)
            warnings.append(
                f"Low SNR ({snr_db:.1f} dB) — excessive background noise. "
                "Accuracy may be reduced."
            )

        if self._noise_floor_db > -30.0:
            issues.append(QualityIssue.HIGH_NOISE_FLOOR)
            warnings.append(
                f"High noise floor ({self._noise_floor_db:.1f} dB) — "
                "consider noise suppression or quieter environment"
            )

        # ── Spectral flatness (0=pure tone, 1=white noise) ────────────────────
        try:
            n_fft = min(512, len(audio))
            spectrum = np.abs(np.fft.rfft(audio[:n_fft])) + 1e-9
            geometric_mean = np.exp(np.mean(np.log(spectrum)))
            arithmetic_mean = float(np.mean(spectrum))
            spectral_flatness = float(geometric_mean / (arithmetic_mean + 1e-9))
            report.spectral_flatness = min(1.0, spectral_flatness)
        except Exception:
            pass

        # ── Packet loss check ─────────────────────────────────────────────────
        now = time.monotonic()
        if self._last_audio_time is not None:
            elapsed_ms = (now - self._last_audio_time) * 1000
            if elapsed_ms > self._expected_chunk_ms * 3:
                issues.append(QualityIssue.PACKET_LOSS)
                warnings.append(
                    f"Audio gap detected ({elapsed_ms:.0f}ms) — possible packet loss or CPU overload"
                )
        self._last_audio_time = now

        # ── Final verdict ─────────────────────────────────────────────────────
        # Only reject audio that is CLIPPED or SILENT — warn on everything else
        blocking_issues = {QualityIssue.CLIPPING, QualityIssue.TOO_QUIET}
        report.issues = issues
        report.warnings = warnings
        report.is_acceptable = not any(i in blocking_issues for i in issues)

        if issues:
            logger.debug(f"Audio quality issues: {[i.name for i in issues]}")

        return report

    def analyse_bytes(self, pcm_bytes: bytes, sr: int = 16000) -> AudioQualityReport:
        """Convenience: analyse raw 16-bit PCM bytes."""
        if not pcm_bytes:
            return AudioQualityReport(is_acceptable=False)
        audio_np = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        return self.analyse(audio_np, sr)

    def reset(self) -> None:
        """Reset rolling state (call between sessions)."""
        self._noise_floor_db = -60.0
        self._last_audio_time = None
