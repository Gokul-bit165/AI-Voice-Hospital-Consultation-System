"""
audio_pipeline.py — Async streaming pipeline orchestrator.

Architecture (incorporating all review improvements):

  Raw PCM bytes (WebSocket)
       ↓
  [Audio Quality Monitor]   → warn/reject if clipping/silent
       ↓
  [VAD - Silero]            → filter silence, merge short pauses
       ↓
  [Noise Suppression - DF3] → remove fan/AC/keyboard noise
       ↓
  [Overlap Detection]       → skip speaker verify if multiple speakers
       ↓
  [Speaker Verification]    → ECAPA-TDNN cosine similarity
       ↓
  [Wake Word Check]         → session active/inactive gating
       ↓
  [ASR - Whisper/Qwen]      → GPU FP16 decode + confidence gating
       ↓
  [Context Manager]         → rolling session context update
       ↓
  [Tanglish + LLM Correct]  → normalize + correct
       ↓
  [Medicine Validator]      → extract + validate medicines
       ↓
  WebSocket JSON output     → partial / final / metrics

GPU parallel streams:
  CUDA Stream 0: Whisper ASR
  CUDA Stream 1: ECAPA Speaker Verification
  CPU:           DeepFilterNet, Silero VAD
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import AsyncGenerator, Callable, Optional

import numpy as np

from backend.speech.config import speech_cfg
from backend.speech.vad.silero_vad import SileroVAD, VADState
from backend.speech.vad.wake_word import WakeWordDetector, WakeWordEvent
from backend.speech.noise.deepfilter import DeepFilterNetSuppressor
from backend.speech.noise.audio_quality import AudioQualityMonitor
from backend.speech.speaker.ecapa_speaker import ECAPASpeakerVerifier
from backend.speech.speaker.overlap_detector import OverlapDetector
from backend.speech.speaker.dynamic_vocab import VocabularyRegistry
from backend.speech.asr.context_manager import context_registry
from backend.speech.postprocess.medical_corrector import create_correction_engine
from backend.speech.validation.medicine_validator import MedicineValidator
from backend.speech.monitoring.metrics import MetricsCollector

logger = logging.getLogger(__name__)


# ── Pipeline output types ─────────────────────────────────────────────────────

@dataclass
class PipelineOutput:
    """A single output event from the pipeline."""
    type: str                    # "partial" | "final" | "error" | "metrics" | "quality_warn"
    session_id: str
    text: str = ""
    stable_prefix: str = ""      # Priority 2: committed stable prefix
    unstable_tail: str = ""      # Priority 2: flickering candidate tail
    confidence: float = 0.0
    speaker_verified: bool = False
    speaker_similarity: float = 0.0
    medicines: list = field(default_factory=list)
    latency_ms: float = 0.0
    chunk_index: int = 0
    quality: dict = field(default_factory=dict)
    health_score: int = 100      # Priority 9: 0-100 Audio Health Score
    health_band: str = "Excellent"
    stage_timings: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    error_code: str = ""
    message: str = ""

    def to_dict(self) -> dict:
        d: dict = {"type": self.type, "session_id": self.session_id}
        if self.type in ("partial", "final"):
            d.update({
                "text": self.text,
                "stable_prefix": self.stable_prefix,
                "unstable_tail": self.unstable_tail,
                "confidence": round(self.confidence, 3),
                "speaker_verified": self.speaker_verified,
                "latency_ms": round(self.latency_ms, 1),
                "chunk_index": self.chunk_index,
                "health_score": self.health_score,
                "health_band": self.health_band,
            })
            if self.stage_timings:
                d["stage_timings"] = self.stage_timings
            if self.type == "final":
                d["medicines"] = [m.to_medicine_schema() for m in self.medicines]
                d["speaker_similarity"] = round(self.speaker_similarity, 3)
        elif self.type == "quality_warn":
            d.update({
                "warnings": self.quality.get("warnings", []),
                "health_score": self.quality.get("health_score", 100),
                "health_band": self.quality.get("health_band", "Excellent"),
                "recommendations": self.quality.get("recommendations", []),
            })
        elif self.type == "metrics":
            d.update(self.metrics)
        elif self.type == "error":
            d.update({"code": self.error_code, "message": self.message})
        return d


# ── Session state ─────────────────────────────────────────────────────────────

@dataclass
class SessionState:
    session_id: str
    doctor_id: Optional[str]
    vad_state: VADState
    chunk_index: int = 0
    chunks_verified: int = 0
    chunks_total: int = 0
    chunks_dropped: int = 0
    confidences: list = field(default_factory=list)
    latencies_ms: list = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)
    listening_active: bool = False  # controlled by wake word / manual start


# ── Pipeline ──────────────────────────────────────────────────────────────────

class AudioPipeline:
    """
    End-to-end streaming audio pipeline.

    One instance per WebSocket session.
    All stages run as asyncio coroutines with bounded queues for back-pressure.
    """

    def __init__(self, session_id: str, doctor_id: Optional[str] = None):
        self.session_id = session_id
        self.doctor_id = doctor_id

        # Shared singleton components (loaded once at service start)
        self._vad = SileroVAD(
            threshold=speech_cfg.VAD_THRESHOLD,
            frame_ms=speech_cfg.VAD_FRAME_MS,
            sample_rate=speech_cfg.VAD_SAMPLE_RATE,
            min_speech_ms=speech_cfg.VAD_MIN_SPEECH_MS,
            max_silence_ms=speech_cfg.VAD_MAX_SILENCE_MS,
            merge_pause_ms=speech_cfg.VAD_MERGE_PAUSE_MS,
        )
        self._noise = DeepFilterNetSuppressor(
            atten_lim_db=speech_cfg.DEEPFILTER_ATTEN_LIM,
            device=speech_cfg.DEEPFILTER_DEVICE,
        )
        self._quality = AudioQualityMonitor(
            clipping_threshold=speech_cfg.AUDIO_CLIPPING_THRESHOLD,
            snr_warn_db=speech_cfg.AUDIO_SNR_WARN_DB,
            min_rms_db=speech_cfg.AUDIO_MIN_RMS_DB,
        )
        self._speaker = ECAPASpeakerVerifier(
            model_dir=speech_cfg.SPEAKER_MODEL_DIR,
            device=speech_cfg.SPEAKER_DEVICE,
            db_path=speech_cfg.SPEECH_DB_PATH,
        )
        self._overlap = OverlapDetector(
            model_dir=speech_cfg.PYANNOTE_MODEL_DIR,
            overlap_threshold=speech_cfg.OVERLAP_THRESHOLD,
        )
        self._wake = WakeWordDetector(
            start_phrases=speech_cfg.WAKE_WORDS_START,
            stop_phrases=speech_cfg.WAKE_WORDS_STOP,
        )
        self._corrector = create_correction_engine()
        self._validator = MedicineValidator()
        self._metrics = MetricsCollector.get_instance()

        # Priority 2: Streaming transcript stabilizer (LCP prefix agreement)
        from backend.speech.stream.stabilizer import StreamingTranscriptStabilizer
        self._stabilizer = StreamingTranscriptStabilizer()

        # Priority 4: Adaptive audio buffer
        from backend.speech.stream.speech_rate import AdaptiveAudioBuffer
        self._adaptive_buffer = AdaptiveAudioBuffer()

        # Priority 5: Self-learning doctor correction engine
        from backend.speech.postprocess.self_learning import SelfLearningCorrectionEngine
        self._self_learning = SelfLearningCorrectionEngine(speech_cfg.SPEECH_DB_PATH, doctor_id)

        # Priority 6: Patient context memory
        from backend.speech.asr.patient_context import patient_context_memory
        self.patient_context = patient_context_memory

        # Priority 7 & 8: VRAM Manager & Session Scheduler
        from backend.speech.monitoring.vram_manager import DynamicVRAMManager
        from backend.speech.monitoring.gpu_scheduler import GPUSessionScheduler
        self._vram_mgr = DynamicVRAMManager.get_instance()
        self._gpu_sched = GPUSessionScheduler.get_instance()

        # Vocabulary registry (per-doctor)
        self._vocab_registry = VocabularyRegistry(
            db_path=speech_cfg.SPEECH_DB_PATH,
            max_terms=speech_cfg.DYNAMIC_VOCAB_MAX_PER_DOCTOR,
            decay_days=speech_cfg.DYNAMIC_VOCAB_DECAY_DAYS,
        )

        # ASR engine (lazy-loaded via factory)
        self._asr = None

        # Session state
        self._state = SessionState(
            session_id=session_id,
            doctor_id=doctor_id,
            vad_state=self._vad.create_state(),
        )

        # Output queue (WebSocket handler reads from this)
        self._output_queue: asyncio.Queue[Optional[PipelineOutput]] = asyncio.Queue(
            maxsize=speech_cfg.PIPELINE_QUEUE_SIZE
        )

        logger.info(f"AudioPipeline created: session={session_id}, doctor={doctor_id}")

    # ── ASR factory ───────────────────────────────────────────────────────────

    def _get_asr(self):
        if self._asr is None:
            if speech_cfg.ASR_ENGINE == "qwen":
                from backend.speech.asr.qwen_engine import QwenEngine
                self._asr = QwenEngine()
            else:
                from backend.speech.asr.whisper_engine import WhisperEngine
                self._asr = WhisperEngine()
        return self._asr

    # ── Main processing ───────────────────────────────────────────────────────

    async def process_chunk(self, pcm_bytes: bytes) -> None:
        """
        Process one incoming PCM chunk from the WebSocket.

        This is the main pipeline entry point.
        Non-blocking: results are placed in self._output_queue.
        """
        t_start = time.monotonic()
        state = self._state
        state.chunks_total += 1

        # ── Stage 1: Audio quality check ──────────────────────────────────────
        if speech_cfg.AUDIO_QUALITY_ENABLED:
            quality_report = self._quality.analyse_bytes(pcm_bytes)
            if not quality_report.is_acceptable:
                state.chunks_dropped += 1
                await self._emit(PipelineOutput(
                    type="quality_warn",
                    session_id=self.session_id,
                    quality=quality_report.to_dict(),
                ))
                return
            elif quality_report.has_issues:
                # Warn but continue processing
                await self._emit(PipelineOutput(
                    type="quality_warn",
                    session_id=self.session_id,
                    quality=quality_report.to_dict(),
                ))

        # ── Stage 2: VAD ──────────────────────────────────────────────────────
        if not speech_cfg.VAD_ENABLED:
            ready_segments = [np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0]
            speech_ended = True
        else:
            ready_segments, speech_started, speech_ended = self._vad.process_streaming(
                state.vad_state, pcm_bytes
            )
            if not ready_segments and not speech_ended:
                # Pure silence — emit nothing
                return

        # ── Stage 3: Process each ready speech segment ────────────────────────
        for segment_np in ready_segments:
            await self._process_segment(segment_np, t_start, is_partial=True)

        # ── Emit partial if speech is ongoing (ASR on buffered chunks) ────────
        if state.vad_state.is_speaking and state.vad_state.speech_chunks:
            buffered = np.concatenate(state.vad_state.speech_chunks)
            if len(buffered) / speech_cfg.VAD_SAMPLE_RATE >= 0.5:
                # Only emit partial every 500ms of buffered audio
                await self._process_segment(buffered, t_start, is_partial=True)

    async def _process_segment(
        self,
        audio_np: np.ndarray,
        t_start: float,
        is_partial: bool = False,
    ) -> None:
        """Process one VAD-confirmed speech segment through the full pipeline."""
        state = self._state
        chunk_idx = state.chunk_index
        state.chunk_index += 1

        sr = speech_cfg.VAD_SAMPLE_RATE

        # ── Stage 3a: Noise suppression ───────────────────────────────────────
        if speech_cfg.NOISE_REDUCTION_ENABLED:
            audio_np, noise_db = await self._noise.enhance_async(audio_np, sr)
        else:
            noise_db = -40.0

        # ── Stage 3b: Overlap detection (skip speaker verify if overlap) ──────
        skip_speaker_verify = False
        if speech_cfg.OVERLAP_DETECTION_ENABLED and len(audio_np) / sr >= 0.5:
            overlap_result = await self._overlap.detect_async(audio_np, sr)
            if overlap_result.has_overlap:
                logger.debug(
                    f"Overlap detected (conf={overlap_result.confidence:.2f}) "
                    "— skipping speaker verification"
                )
                skip_speaker_verify = True

        # ── Stage 3c: Speaker verification ───────────────────────────────────
        speaker_verified = True   # Default: pass-through if no profile
        speaker_similarity = 1.0

        if speech_cfg.SPEAKER_VERIFY_ENABLED and not skip_speaker_verify and self.doctor_id:
            verify_result = await self._speaker.verify_async(self.doctor_id, audio_np, sr)
            speaker_verified = verify_result.verified
            speaker_similarity = verify_result.similarity

            if not speaker_verified:
                state.chunks_dropped += 1
                logger.debug(
                    f"Speaker not verified (sim={speaker_similarity:.2f}) — skipping ASR"
                )
                return

        if speaker_verified:
            state.chunks_verified += 1

        # ── Stage 3d: Wake word gate ──────────────────────────────────────────
        if speech_cfg.WAKE_WORD_ENABLED and not state.listening_active:
            # Check wake word on every chunk when inactive
            # Use a fast tiny decode for wake word detection (handled by wake_word.py
            # using fuzzy keyword matching on the first partial ASR output below)
            pass  # Wake word is checked after ASR output below

        # ── Stage 3e: ASR with Patient & Doctor Context ──────────────────────
        asr = self._get_asr()
        context_obj = await context_registry.get_or_create(self.session_id)

        # Priority 6: Get patient context prompt hint
        patient_hint = self.patient_context.build_patient_prompt_hint(
            getattr(state, "patient_id", None)
        )

        # Build prompt from patient context + rolling context + doctor vocab
        if self.doctor_id:
            vocab = self._vocab_registry.get(self.doctor_id)
            base_terms = self._validator._term_keys[:50]  # top 50 global terms
            doctor_prompt = vocab.build_whisper_prompt(
                [self._validator._term_map.get(k, k) for k in base_terms[:30]]
            )
        else:
            doctor_prompt = ""

        initial_prompt = " ".join(filter(None, [patient_hint, doctor_prompt]))
        context_str = await context_obj.build_full_prompt(initial_prompt)

        # Priority 7 & 8: VRAM check and GPU scheduler slot acquisition
        bypass_llm = self._vram_mgr.should_bypass_llm()
        t_asr_start = time.monotonic()

        slot = await self._gpu_sched.acquire_gpu_slot(self.session_id, is_speaking=True)
        try:
            if is_partial:
                asr_result = await asr.transcribe_streaming(
                    audio_np, context=context_str, initial_prompt=initial_prompt
                )
            else:
                asr_result = await asr.transcribe(
                    audio_np, context=context_str, initial_prompt=initial_prompt
                )
        finally:
            self._gpu_sched.release_gpu_slot(self.session_id)

        self._metrics.record_stage_timing("asr", (time.monotonic() - t_asr_start) * 1000)

        if not asr_result.text.strip():
            return

        # ── Stage 3f: Wake word check on ASR output (if enabled) ──────────────
        if speech_cfg.WAKE_WORD_ENABLED and self._wake.enabled:
            ww_result = self._wake.detect(asr_result.text)
            if ww_result.event == WakeWordEvent.START:
                state.listening_active = True
                await self._emit(PipelineOutput(
                    type="partial",
                    session_id=self.session_id,
                    text="[Listening started]",
                    chunk_index=chunk_idx,
                ))
                return
            elif ww_result.event == WakeWordEvent.STOP:
                state.listening_active = False
                await self._emit(PipelineOutput(
                    type="partial",
                    session_id=self.session_id,
                    text="[Listening stopped]",
                    chunk_index=chunk_idx,
                ))
                return

        # Gate: if wake word enabled and not active, suppress output
        if speech_cfg.WAKE_WORD_ENABLED and self._wake.enabled and not state.listening_active:
            return

        # ── Stage 3g: Emit partial with Stabilization Layer (Priority 2) ─────
        if is_partial:
            state.confidences.append(asr_result.confidence)
            latency_ms = (time.monotonic() - t_start) * 1000
            state.latencies_ms.append(latency_ms)

            # Priority 2: Stabilization layer calculates stable prefix vs unstable tail
            stabilized = self._stabilizer.update(asr_result.text)

            await self._emit(PipelineOutput(
                type="partial",
                session_id=self.session_id,
                text=stabilized.full_text,
                stable_prefix=stabilized.stable_prefix,
                unstable_tail=stabilized.unstable_tail,
                confidence=asr_result.confidence,
                speaker_verified=speaker_verified,
                speaker_similarity=speaker_similarity,
                latency_ms=latency_ms,
                chunk_index=chunk_idx,
            ))
            return

        # ── Stage 3h: Post-processing & Self-Learning (Priority 5 & 7) ────────
        t_corr_start = time.monotonic()

        # Step A: Apply Priority 5 Self-Learning doctor manual corrections first
        learned_corrected = self._self_learning.apply(asr_result.text)

        # Step B: Apply Medical Corrector (Rule-Based if VRAM > 90% or LLM disabled)
        if bypass_llm:
            from backend.speech.postprocess.medical_corrector import RuleBasedCorrectionEngine
            corrector_impl = RuleBasedCorrectionEngine()
            corrected = corrector_impl.correct_sync(learned_corrected)
        else:
            corrected = await self._corrector.correct(learned_corrected)

        self._metrics.record_stage_timing("corrector", (time.monotonic() - t_corr_start) * 1000)

        # ── Stage 3i: Medicine validation with LRU cache (Priority 10 & 12) ──
        t_val_start = time.monotonic()
        validation = self._validator.validate(corrected)
        final_text = validation.corrected_transcript
        self._metrics.record_stage_timing("validator", (time.monotonic() - t_val_start) * 1000)

        # Priority 2: Finalize stabilizer for end-of-turn
        stabilized_final = self._stabilizer.finalize(final_text)

        # ── Stage 3j: Update context + adaptive speech rate buffer (Priority 4) ─
        medicine_names = [m.normalized_name for m in validation.medicines]
        await context_obj.add(
            text=final_text,
            confidence=asr_result.confidence,
            chunk_index=chunk_idx,
            medicines=medicine_names,
        )

        # Priority 4: Adaptive speech rate calculation
        audio_dur_sec = len(audio_np) / sr
        word_cnt = len(final_text.split())
        self._adaptive_buffer.record_turn(word_cnt, audio_dur_sec)

        if self.doctor_id and medicine_names:
            vocab = self._vocab_registry.get(self.doctor_id)
            vocab.record_terms(medicine_names)

        # ── Stage 3k: Emit final ──────────────────────────────────────────────
        latency_ms = (time.monotonic() - t_start) * 1000
        state.latencies_ms.append(latency_ms)
        state.confidences.append(asr_result.confidence)

        self._metrics.record_latency(latency_ms, is_final=True)
        self._metrics.record_rtf(asr_result.rtf)

        await self._emit(PipelineOutput(
            type="final",
            session_id=self.session_id,
            text=stabilized_final.full_text,
            stable_prefix=stabilized_final.stable_prefix,
            unstable_tail="",
            confidence=asr_result.confidence,
            speaker_verified=speaker_verified,
            speaker_similarity=speaker_similarity,
            medicines=validation.medicines,
            latency_ms=latency_ms,
            chunk_index=chunk_idx,
        ))

    # ── Output queue ──────────────────────────────────────────────────────────

    async def _emit(self, output: PipelineOutput) -> None:
        """Non-blocking emit to output queue (drop if full to prevent backpressure)."""
        try:
            self._output_queue.put_nowait(output)
        except asyncio.QueueFull:
            self._state.chunks_dropped += 1
            logger.warning(f"Output queue full — dropped {output.type} event")

    async def output_stream(self) -> AsyncGenerator[PipelineOutput, None]:
        """Async generator: yields pipeline output events for WebSocket sending."""
        while True:
            item = await self._output_queue.get()
            if item is None:
                break
            yield item

    async def close(self) -> None:
        """Clean up session resources."""
        await context_registry.destroy(self.session_id)
        await self._output_queue.put(None)  # signal end
        self._quality.reset()
        self._vad.reset_state(self._state.vad_state)
        logger.info(
            f"Session closed: {self.session_id} — "
            f"{self._state.chunks_total} chunks, "
            f"{self._state.chunks_verified} verified, "
            f"{self._state.chunks_dropped} dropped"
        )

    # ── Wake word manual control ──────────────────────────────────────────────

    def activate(self) -> None:
        """Manually activate listening (e.g., user clicks button in UI)."""
        self._state.listening_active = True
        self._wake.force_activate()

    def deactivate(self) -> None:
        """Manually deactivate listening."""
        self._state.listening_active = False
        self._wake.force_deactivate()

    @property
    def session_stats(self) -> dict:
        s = self._state
        return {
            "session_id": s.session_id,
            "doctor_id": s.doctor_id,
            "chunks_total": s.chunks_total,
            "chunks_verified": s.chunks_verified,
            "chunks_dropped": s.chunks_dropped,
            "avg_confidence": sum(s.confidences) / len(s.confidences) if s.confidences else 0,
            "avg_latency_ms": sum(s.latencies_ms) / len(s.latencies_ms) if s.latencies_ms else 0,
            "elapsed_sec": round(time.monotonic() - s.started_at, 1),
            "listening_active": s.listening_active,
        }
