"""
engine.py — Speech pipeline singleton orchestrator.

Responsible for:
  1. Model preloading on startup (in correct order to avoid OOM)
  2. GPU warmup (pre-compiles CUDA kernels)
  3. Exposing a single entry point for the pipeline
  4. Graceful shutdown

Startup sequence (order matters for VRAM):
  1. Silero VAD       → CPU, negligible
  2. DeepFilterNet3   → CPU, negligible
  3. ECAPA-TDNN       → CUDA Stream 1, ~0.5 GB
  4. Faster-Whisper   → CUDA Stream 0, ~3.0 GB
  5. Qwen2.5-3B LLM   → GPU partial, ~2.5 GB
  Total: ~6.0 GB / 12 GB available ✓
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from backend.speech.config import speech_cfg
from backend.speech.models.speech_db import init_db

logger = logging.getLogger(__name__)


class SpeechEngine:
    """
    Global speech engine orchestrator — singleton.

    Import and call `await SpeechEngine.get().startup()` on app lifespan start.
    """

    _instance: Optional["SpeechEngine"] = None

    @classmethod
    def get(cls) -> "SpeechEngine":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        self._ready = False
        self._startup_time: float = 0.0
        self.vad = None
        self.noise_reducer = None
        self.speaker_verifier = None
        self.asr = None
        self.llm = None

    async def startup(self) -> None:
        """
        Full startup sequence: init DB, preload models, GPU warmup.
        Called once from FastAPI lifespan.
        """
        t_start = time.monotonic()
        logger.info("="*60)
        logger.info("Speech Engine startup sequence beginning...")
        logger.info("="*60)

        # ── 1. Init SQLite DB ─────────────────────────────────────────────────
        logger.info("[1/6] Initializing SQLite speech database...")
        try:
            import os
            os.makedirs(os.path.dirname(speech_cfg.SPEECH_DB_PATH), exist_ok=True)
            os.makedirs(speech_cfg.SPEAKER_EMBEDDINGS_DIR, exist_ok=True)
            init_db(speech_cfg.SPEECH_DB_PATH)
            logger.info(f"      SQLite DB ready: {speech_cfg.SPEECH_DB_PATH}")
        except Exception as e:
            logger.error(f"      DB init failed: {e}")

        # ── 2. Preload Silero VAD (CPU) ────────────────────────────────────────
        logger.info("[2/6] Loading Silero VAD (CPU)...")
        try:
            from backend.speech.vad.silero_vad import SileroVAD
            self.vad = SileroVAD(threshold=speech_cfg.VAD_THRESHOLD)
            dummy_frame = bytes(int(16000 * 0.03) * 2)  # 30ms silence
            self.vad.is_speech(dummy_frame)
            logger.info("      Silero VAD loaded ✓")
        except Exception as e:
            logger.warning(f"      Silero VAD failed: {e} (will use amplitude fallback)")
            self.vad = None

        # ── 3. Preload DeepFilterNet (CPU) ────────────────────────────────────
        if speech_cfg.NOISE_REDUCTION_ENABLED:
            logger.info("[3/6] Loading DeepFilterNet3 (CPU)...")
            try:
                from backend.speech.noise.deepfilter import DeepFilterNetSuppressor
                import numpy as np
                self.noise_reducer = DeepFilterNetSuppressor()
                dummy_audio = np.zeros(16000, dtype=np.float32)
                self.noise_reducer.enhance(dummy_audio, 16000)
                logger.info("      DeepFilterNet3 loaded ✓")
            except Exception as e:
                logger.warning(f"      DeepFilterNet3 failed: {e} (will use spectral subtraction)")
                self.noise_reducer = None
        else:
            logger.info("[3/6] Noise reduction disabled — skipping")

        # ── 4. Preload ECAPA-TDNN speaker model ────────────────────────────────
        if speech_cfg.SPEAKER_VERIFY_ENABLED:
            logger.info("[4/6] Loading ECAPA-TDNN speaker model (GPU)...")
            try:
                from backend.speech.speaker.ecapa_speaker import ECAPASpeakerVerifier
                self.speaker_verifier = ECAPASpeakerVerifier(
                    model_dir=speech_cfg.SPEAKER_MODEL_DIR,
                    device=speech_cfg.SPEAKER_DEVICE,
                    db_path=speech_cfg.SPEECH_DB_PATH,
                )
                self.speaker_verifier._load_model()
                logger.info("      ECAPA-TDNN loaded ✓")
            except Exception as e:
                logger.warning(f"      ECAPA-TDNN failed: {e} (speaker verification disabled)")
                self.speaker_verifier = None
        else:
            logger.info("[4/6] Speaker verification disabled — skipping")

        # ── 5. Preload ASR engine (GPU) ────────────────────────────────────────
        logger.info(f"[5/6] Loading ASR engine: {speech_cfg.ASR_ENGINE} (GPU)...")
        try:
            if speech_cfg.ASR_ENGINE == "qwen":
                from backend.speech.asr.qwen_engine import QwenEngine
                self.asr = QwenEngine()
            else:
                from backend.speech.asr.whisper_engine import WhisperEngine
                self.asr = WhisperEngine()

            if speech_cfg.GPU_WARMUP_ENABLED:
                logger.info("      Running GPU warmup pass...")
                await self.asr.warmup()
            else:
                self.asr._load_model()

            logger.info(f"      {speech_cfg.ASR_ENGINE} engine loaded ✓")
        except Exception as e:
            logger.error(f"      ASR engine failed to load: {e}")
            self.asr = None

        # ── 6. Preload LLM corrector ──────────────────────────────────────────
        if speech_cfg.LOCAL_LLM_ENABLED:
            logger.info("[6/6] Loading LLM medical corrector (Qwen2.5-3B)...")
            try:
                from backend.speech.postprocess.medical_corrector import LLMCorrectionEngine
                self.llm = LLMCorrectionEngine()
                self.llm._load()
                logger.info("      LLM corrector loaded ✓")
            except Exception as e:
                logger.warning(f"      LLM corrector failed: {e} (will use rule-based)")
                self.llm = None
        else:
            logger.info("[6/6] LLM disabled — using rule-based corrector")

        # ── Done ──────────────────────────────────────────────────────────────
        elapsed = time.monotonic() - t_start
        self._startup_time = elapsed
        self._ready = True

        logger.info("="*60)
        logger.info(f"Speech Engine ready in {elapsed:.1f}s")
        logger.info(f"  ASR Engine:        {speech_cfg.ASR_ENGINE}")
        logger.info(f"  VAD:               {'enabled' if speech_cfg.VAD_ENABLED else 'disabled'}")
        logger.info(f"  Noise reduction:   {'enabled' if speech_cfg.NOISE_REDUCTION_ENABLED else 'disabled'}")
        logger.info(f"  Speaker verify:    {'enabled' if speech_cfg.SPEAKER_VERIFY_ENABLED else 'disabled'}")
        logger.info(f"  Wake word:         {'enabled' if speech_cfg.WAKE_WORD_ENABLED else 'disabled'}")
        logger.info(f"  Local LLM:         {'enabled' if speech_cfg.LOCAL_LLM_ENABLED else 'disabled'}")
        logger.info("="*60)

    async def shutdown(self) -> None:
        """Clean shutdown — release GPU resources."""
        logger.info("Speech Engine shutting down...")
        self._ready = False
        self.vad = None
        self.noise_reducer = None
        self.speaker_verifier = None
        self.asr = None
        self.llm = None

    @property
    def is_ready(self) -> bool:
        return self._ready

    @property
    def startup_time(self) -> float:
        return self._startup_time
