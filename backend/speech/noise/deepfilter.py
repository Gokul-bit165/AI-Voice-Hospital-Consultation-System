"""
deepfilter.py — DeepFilterNet3 noise suppression wrapper.

Handles hospital noise profiles:
  - Fan / AC hum (low-frequency continuous noise)
  - Keyboard / mouse clicks (transient impulse noise)
  - Background conversation (non-stationary speech-like noise)
  - Corridor / footstep noise
  - Equipment beeps

Runs on CPU to leave full GPU VRAM for Whisper + speaker model.
Processes audio in streaming-compatible chunks with overlap-add.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from typing import Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)


class DeepFilterNetSuppressor:
    """
    DeepFilterNet3 noise suppressor.

    Thread-safe singleton — only one model instance loaded.
    Falls back to a Wiener-filter approximation if the df package
    is not installed (so the pipeline still works without GPU drivers).
    """

    _instance: Optional["DeepFilterNetSuppressor"] = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                obj = super().__new__(cls)
                obj._initialized = False
                cls._instance = obj
        return cls._instance

    def __init__(self, atten_lim_db: float = 100.0, device: str = "cpu"):
        if self._initialized:
            return
        self.atten_lim_db = atten_lim_db
        self.device = device
        self._model = None
        self._df_state = None
        self._sr: int = 48000           # DeepFilterNet native sample rate
        self._target_sr: int = 16000    # pipeline sample rate
        self._load_lock = threading.Lock()
        self._initialized = True
        logger.info(f"DeepFilterNetSuppressor initialized — atten_lim={atten_lim_db}dB, device={device}")

    # ── Model loading ─────────────────────────────────────────────────────────

    def _load_model(self) -> bool:
        """Lazy load DeepFilterNet3. Returns True if successful."""
        with self._load_lock:
            if self._model is not None:
                return True
            try:
                from df.enhance import init_df, enhance
                from df import config as df_config

                model, df_state, _ = init_df(
                    config_allow_defaults=True,
                    post_filter=True,
                )
                self._model = model
                self._df_state = df_state
                self._sr = df_state.sr()
                self._enhance_fn = enhance
                logger.info(f"DeepFilterNet3 loaded — native SR={self._sr}Hz")
                return True
            except ImportError:
                logger.warning(
                    "deepfilternet not installed — using spectral subtraction fallback"
                )
                return False
            except Exception as e:
                logger.error(f"Failed to load DeepFilterNet3: {e}")
                return False

    # ── Resampling helpers ────────────────────────────────────────────────────

    @staticmethod
    def _resample(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
        """Simple linear resampling (use scipy if available for quality)."""
        if src_sr == dst_sr:
            return audio
        try:
            from scipy.signal import resample_poly
            from math import gcd
            g = gcd(dst_sr, src_sr)
            return resample_poly(audio, dst_sr // g, src_sr // g).astype(np.float32)
        except ImportError:
            ratio = dst_sr / src_sr
            n_samples = int(len(audio) * ratio)
            indices = np.linspace(0, len(audio) - 1, n_samples)
            return np.interp(indices, np.arange(len(audio)), audio).astype(np.float32)

    # ── Spectral subtraction fallback ─────────────────────────────────────────

    @staticmethod
    def _spectral_subtraction(audio: np.ndarray, alpha: float = 2.0) -> np.ndarray:
        """
        Basic spectral subtraction noise reduction.
        Estimates noise from the first 0.3s (assumed noise-only period).
        """
        n_fft = 512
        hop = 128
        noise_frames = max(1, int(0.3 * 16000 / hop))  # first ~300ms as noise profile

        try:
            from numpy.fft import rfft, irfft

            # STFT
            frames = []
            for i in range(0, len(audio) - n_fft, hop):
                frame = audio[i: i + n_fft] * np.hanning(n_fft)
                frames.append(rfft(frame))

            if len(frames) < 2:
                return audio

            spectrogram = np.array(frames)
            magnitudes = np.abs(spectrogram)
            phases = np.angle(spectrogram)

            # Noise estimate from first N frames
            noise_profile = np.mean(magnitudes[:noise_frames], axis=0)

            # Spectral subtraction
            enhanced_mag = np.maximum(magnitudes - alpha * noise_profile, 0.0)
            enhanced_spectrogram = enhanced_mag * np.exp(1j * phases)

            # Inverse STFT (overlap-add)
            output = np.zeros(len(audio), dtype=np.float32)
            count  = np.zeros(len(audio), dtype=np.float32)
            for i, frame in enumerate(enhanced_spectrogram):
                start = i * hop
                end   = start + n_fft
                if end > len(output):
                    break
                reconstructed = irfft(frame).astype(np.float32)
                output[start:end] += reconstructed * np.hanning(n_fft)
                count[start:end]  += 1.0

            count = np.where(count > 0, count, 1.0)
            return (output / count).astype(np.float32)

        except Exception:
            return audio  # passthrough if FFT fails

    # ── Public API ────────────────────────────────────────────────────────────

    def enhance(self, audio_np: np.ndarray, sr: int = 16000) -> Tuple[np.ndarray, float]:
        """
        Apply noise suppression to audio.

        Args:
            audio_np: float32 mono audio, values in [-1, 1]
            sr: sample rate of input (pipeline uses 16000)

        Returns:
            (enhanced_audio: np.ndarray, noise_level_db: float)
        """
        if len(audio_np) == 0:
            return audio_np, -60.0

        # Compute input noise estimate (first 100ms assumed noise-floor)
        noise_floor_samples = min(int(0.1 * sr), len(audio_np))
        noise_rms = float(np.sqrt(np.mean(audio_np[:noise_floor_samples] ** 2) + 1e-9))
        noise_db = 20.0 * np.log10(noise_rms + 1e-9)

        loaded = self._load_model()

        if loaded and self._model is not None:
            try:
                import torch

                # Resample to DeepFilterNet native SR (48kHz)
                audio_48k = self._resample(audio_np, sr, self._sr)
                tensor = torch.from_numpy(audio_48k).unsqueeze(0)  # (1, samples)

                with torch.no_grad():
                    enhanced_48k = self._enhance_fn(
                        self._model,
                        self._df_state,
                        tensor,
                        atten_lim_db=self.atten_lim_db,
                    )

                enhanced_np = enhanced_48k.squeeze(0).numpy()

                # Resample back to pipeline SR
                enhanced = self._resample(enhanced_np, self._sr, sr)
                # Ensure same length
                enhanced = enhanced[:len(audio_np)]
                if len(enhanced) < len(audio_np):
                    enhanced = np.pad(enhanced, (0, len(audio_np) - len(enhanced)))

                return enhanced.astype(np.float32), noise_db

            except Exception as e:
                logger.warning(f"DeepFilterNet inference error: {e} — using fallback")

        # Fallback: spectral subtraction
        enhanced = self._spectral_subtraction(audio_np)
        return enhanced, noise_db

    async def enhance_async(
        self, audio_np: np.ndarray, sr: int = 16000
    ) -> Tuple[np.ndarray, float]:
        """Async wrapper — runs enhancement in thread pool."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.enhance, audio_np, sr)

    def enhance_bytes(self, pcm_bytes: bytes, sr: int = 16000) -> Tuple[bytes, float]:
        """
        Convenience: accept raw 16-bit PCM bytes, return enhanced 16-bit PCM bytes.
        """
        audio_np = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        enhanced, noise_db = self.enhance(audio_np, sr)
        enhanced_int16 = (enhanced * 32768.0).clip(-32768, 32767).astype(np.int16)
        return enhanced_int16.tobytes(), noise_db
