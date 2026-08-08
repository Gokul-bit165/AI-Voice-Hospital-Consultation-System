"""
ecapa_speaker.py — ECAPA-TDNN speaker verification via SpeechBrain.

Workflow:
  1. Doctor enrolls with 20s of audio → 192-dim embedding stored in SQLite
  2. Every incoming chunk → embed → cosine similarity vs. stored embedding
  3. If similarity > per-doctor threshold → verified → send to ASR
  4. If similarity < threshold → not verified → skip ASR

CUDA stream integration:
  Uses CUDA Stream 1 (concurrent with Whisper on Stream 0) to hide
  verification latency behind ASR decode time.

Overlap handling (integrated with overlap_detector.py):
  If OverlapDetector flags multiple speakers, skip verification
  but still transcribe (doctor voice assumed dominant).
"""
from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np

from backend.speech.config import speech_cfg
from backend.speech.models.speech_db import (
    save_embedding, load_embedding, delete_embedding, list_registered_doctors
)

logger = logging.getLogger(__name__)


@dataclass
class VerifyResult:
    verified: bool
    similarity: float
    threshold: float
    doctor_id: str
    method: str = "ecapa_tdnn"
    embedding_cached: bool = False


class ECAPASpeakerVerifier:
    """
    ECAPA-TDNN speaker verification using SpeechBrain.

    Thread-safe singleton. Uses torch CUDA streams for parallel
    execution alongside the Whisper ASR engine.
    """

    _instance: Optional["ECAPASpeakerVerifier"] = None
    _class_lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._class_lock:
            if cls._instance is None:
                obj = super().__new__(cls)
                obj._initialized = False
                cls._instance = obj
        return cls._instance

    def __init__(
        self,
        model_dir: str = "/models/speaker",
        device: str = "cuda",
        db_path: str = "/app/data/speech.db",
    ):
        if self._initialized:
            return
        self.model_dir = model_dir
        self.device = device
        self.db_path = db_path
        self._model = None
        self._load_lock = threading.Lock()
        self._cuda_stream = None
        self._initialized = True
        logger.info(f"ECAPASpeakerVerifier initialized — device={device}")

    # ── Model loading ─────────────────────────────────────────────────────────

    def _load_model(self) -> bool:
        with self._load_lock:
            if self._model is not None:
                return True
            try:
                from speechbrain.inference.speaker import SpeakerRecognition
                import torch

                self._model = SpeakerRecognition.from_hparams(
                    source="speechbrain/spkrec-ecapa-voxceleb",
                    savedir=self.model_dir,
                    run_opts={"device": self.device},
                )

                # Set up CUDA stream for parallel execution (Stream 1)
                if self.device == "cuda" and torch.cuda.is_available():
                    self._cuda_stream = torch.cuda.Stream(device=self.device)

                logger.info(f"ECAPA-TDNN model loaded on {self.device}")
                return True

            except ImportError:
                logger.error("speechbrain not installed — speaker verification disabled")
                return False
            except Exception as e:
                logger.error(f"Failed to load ECAPA-TDNN: {e}")
                return False

    # ── Embedding computation ─────────────────────────────────────────────────

    def _embed(self, audio_np: np.ndarray, sr: int = 16000) -> Optional[np.ndarray]:
        """Compute 192-dim d-vector embedding for an audio clip."""
        if not self._load_model() or self._model is None:
            return None

        try:
            import torch

            # Resample if needed (ECAPA expects 16kHz)
            if sr != 16000:
                from scipy.signal import resample_poly
                from math import gcd
                g = gcd(16000, sr)
                audio_np = resample_poly(audio_np, 16000 // g, sr // g).astype(np.float32)

            tensor = torch.from_numpy(audio_np).unsqueeze(0)  # (1, samples)

            if self._cuda_stream is not None:
                with torch.cuda.stream(self._cuda_stream):
                    with torch.no_grad():
                        embedding = self._model.encode_batch(tensor)
                    self._cuda_stream.synchronize()
            else:
                with torch.no_grad():
                    embedding = self._model.encode_batch(tensor)

            emb_np = embedding.squeeze().cpu().numpy().astype(np.float32)

            # L2 normalize for cosine similarity via dot product
            norm = np.linalg.norm(emb_np)
            if norm > 0:
                emb_np = emb_np / norm

            return emb_np

        except Exception as e:
            logger.error(f"Embedding computation failed: {e}")
            return None

    # ── Enrolment ─────────────────────────────────────────────────────────────

    def register(
        self,
        doctor_id: str,
        audio_np: np.ndarray,
        sr: int = 16000,
        threshold: float = None,
        label: str = "default",
    ) -> Tuple[bool, str]:
        """
        Enrol a doctor's voice profile. Supports adding multiple embeddings (Priority 3)
        for different conditions (morning, afternoon, mask, different mic).
        """
        if len(audio_np) / sr < speech_cfg.SPEAKER_MIN_AUDIO_SEC:
            return False, f"Audio too short — need at least {speech_cfg.SPEAKER_MIN_AUDIO_SEC}s"

        embedding = self._embed(audio_np, sr)
        if embedding is None:
            return False, "Embedding computation failed — check model installation"

        thr = threshold or speech_cfg.SPEAKER_DEFAULT_THRESHOLD
        from backend.speech.models.speech_db import save_profile_embedding
        save_profile_embedding(
            self.db_path, doctor_id, embedding, label=label, threshold=thr,
            max_profiles=speech_cfg.MAX_SPEAKER_PROFILES_PER_DOCTOR
        )
        logger.info(f"Speaker profile sample registered: doctor_id={doctor_id}, label={label}, threshold={thr}")
        return True, "Speaker profile sample registered successfully"

    def verify(
        self,
        doctor_id: str,
        audio_np: np.ndarray,
        sr: int = 16000,
    ) -> VerifyResult:
        """
        Verify incoming audio clip against all stored profile embeddings for the doctor.
        Applies multi-embedding clustering & majority voting (Priority 3).
        """
        from backend.speech.models.speech_db import load_profile_embeddings
        profiles = load_profile_embeddings(self.db_path, doctor_id)

        if not profiles:
            logger.debug(f"No embeddings registered for doctor_id={doctor_id}")
            return VerifyResult(
                verified=False, similarity=0.0,
                threshold=speech_cfg.SPEAKER_DEFAULT_THRESHOLD,
                doctor_id=doctor_id, method="no_profile"
            )

        if len(audio_np) / sr < speech_cfg.SPEAKER_MIN_AUDIO_SEC:
            # Chunk too short to verify — pass through
            return VerifyResult(
                verified=True, similarity=profiles[0][1],
                threshold=profiles[0][1], doctor_id=doctor_id,
                method="too_short_passthrough"
            )

        probe_emb = self._embed(audio_np, sr)
        if probe_emb is None:
            return VerifyResult(
                verified=False, similarity=0.0,
                threshold=profiles[0][1], doctor_id=doctor_id, method="embed_failed"
            )

        # Calculate cosine similarity vs every registered profile embedding
        similarities = []
        pass_count = 0
        threshold = profiles[0][1]

        for emb, thr, _ in profiles:
            sim = float(np.dot(emb, probe_emb))
            similarities.append(sim)
            if sim >= thr:
                pass_count += 1

        best_similarity = max(similarities)
        avg_similarity = float(np.mean(similarities))

        # Majority vote check
        majority_ratio = pass_count / len(profiles)
        verified = majority_ratio >= speech_cfg.SPEAKER_MAJORITY_VOTE_RATIO or best_similarity >= (threshold + 0.05)

        logger.debug(
            f"Speaker multi-profile check: doctor={doctor_id}, "
            f"best_sim={best_similarity:.3f}, avg_sim={avg_similarity:.3f}, "
            f"passed={pass_count}/{len(profiles)}, verified={verified}"
        )

        return VerifyResult(
            verified=verified,
            similarity=best_similarity,
            threshold=threshold,
            doctor_id=doctor_id,
            method="ecapa_multi_profile",
        )


    def verify_bytes(
        self,
        doctor_id: str,
        pcm_bytes: bytes,
        sr: int = 16000,
    ) -> VerifyResult:
        audio_np = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        return self.verify(doctor_id, audio_np, sr)

    # ── Async wrappers ────────────────────────────────────────────────────────

    async def verify_async(
        self, doctor_id: str, audio_np: np.ndarray, sr: int = 16000
    ) -> VerifyResult:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.verify, doctor_id, audio_np, sr)

    async def register_async(
        self, doctor_id: str, audio_np: np.ndarray, sr: int = 16000,
        threshold: float = None,
    ) -> Tuple[bool, str]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.register, doctor_id, audio_np, sr, threshold)

    # ── Management ────────────────────────────────────────────────────────────

    def is_registered(self, doctor_id: str) -> bool:
        return load_embedding(self.db_path, doctor_id) is not None

    def delete_profile(self, doctor_id: str) -> bool:
        return delete_embedding(self.db_path, doctor_id)

    def list_registered(self) -> list[str]:
        return list_registered_doctors(self.db_path)

    def set_threshold(self, doctor_id: str, threshold: float) -> bool:
        """Update per-doctor similarity threshold."""
        stored = load_embedding(self.db_path, doctor_id)
        if stored is None:
            return False
        emb, _ = stored
        save_embedding(self.db_path, doctor_id, emb, threshold=threshold)
        logger.info(f"Threshold updated for doctor={doctor_id}: {threshold}")
        return True
