"""
test_integration.py — End-to-end integration test for the speech pipeline.

Tests the full VAD → Noise → ASR → Correction → Validation path
WITHOUT a GPU — models are mocked so this runs in CI.
"""
import pytest
import asyncio
import numpy as np
from unittest.mock import AsyncMock, MagicMock, patch

from backend.speech.postprocess.tanglish_normalizer import normalize_tanglish
from backend.speech.postprocess.medical_corrector import RuleBasedCorrectionEngine
from backend.speech.validation.medicine_validator import MedicineValidator
from backend.speech.asr.context_manager import ConversationContext, context_registry
from backend.speech.noise.audio_quality import AudioQualityMonitor


@pytest.fixture
def test_medicines(tmp_path):
    import json
    medicines = ["Metformin 500mg", "Amoxicillin 500mg", "Paracetamol", "Pantoprazole 40mg"]
    p = tmp_path / "medicines.json"
    p.write_text(json.dumps(medicines))
    return str(p)


class TestFullPostProcessPipeline:
    """Test Tanglish → LLM → Validator chain (no GPU, rule-based corrector)."""

    @pytest.fixture
    def pipeline_components(self, test_medicines):
        corrector = RuleBasedCorrectionEngine()
        validator = MedicineValidator(medicines_path=test_medicines, fuzzy_threshold=80)
        return corrector, validator

    def test_tanglish_to_validated(self, pipeline_components):
        """Full post-process chain: Tanglish → correct → validate medicines."""
        corrector, validator = pipeline_components

        raw = "patient-ku Metfomin 500mg BD-la konjam naalu days"
        # Step 1: Tanglish normalize (within corrector)
        corrected = corrector.correct_sync(raw)
        assert "patient" in corrected

        # Step 2: Medicine validation
        result = validator.validate(corrected)
        assert isinstance(result.corrected_transcript, str)

    def test_multiple_medicines_extracted(self, pipeline_components):
        corrector, validator = pipeline_components
        raw = "Amoxicillin 500mg TDS for 5 days and Paracetamol SOS"
        corrected = corrector.correct_sync(raw)
        result = validator.validate(corrected)
        assert len(result.medicines) >= 1

    def test_zero_medicine_prescription(self, pipeline_components):
        corrector, validator = pipeline_components
        raw = "Patient is feeling better. Review in one week."
        corrected = corrector.correct_sync(raw)
        result = validator.validate(corrected)
        # Should not crash — just return empty medicines list
        assert isinstance(result.medicines, list)

    def test_audio_quality_gate_rejects_silence(self):
        monitor = AudioQualityMonitor()
        silent = np.zeros(16000, dtype=np.float32)
        report = monitor.analyse(silent)
        assert not report.is_acceptable

    def test_audio_quality_passes_speech(self):
        monitor = AudioQualityMonitor()
        t = np.linspace(0, 1, 16000)
        audio = (np.sin(2 * np.pi * 200 * t) * 0.3).astype(np.float32)
        report = monitor.analyse(audio)
        assert report.is_acceptable


class TestContextIntegration:
    @pytest.mark.asyncio
    async def test_context_builds_whisper_prompt(self):
        ctx = ConversationContext("integration-ctx-001", max_turns=5)
        await ctx.add("Metformin 500mg BD", medicines=["Metformin"])
        await ctx.add("HbA1c after 3 months", medicines=["HbA1c"])
        prompt = await ctx.build_full_prompt(base_vocab="Paracetamol, Amoxicillin")
        assert isinstance(prompt, str)
        assert len(prompt) > 0
        assert len(prompt) <= 896

    @pytest.mark.asyncio
    async def test_context_registry_get_or_create(self):
        ctx1 = await context_registry.get_or_create("reg-test-001")
        ctx2 = await context_registry.get_or_create("reg-test-001")
        assert ctx1 is ctx2

    @pytest.mark.asyncio
    async def test_context_registry_destroy(self):
        await context_registry.get_or_create("destroy-test-001")
        await context_registry.destroy("destroy-test-001")
        assert "destroy-test-001" not in await context_registry.active_sessions()


class TestMockedASRPipeline:
    """Test AudioPipeline with mocked GPU models — runs without GPU."""

    @pytest.mark.asyncio
    async def test_pipeline_processes_chunk_without_crash(self, test_medicines, tmp_path):
        """Pipeline should not crash even with mocked components."""
        from backend.speech.stream.audio_pipeline import AudioPipeline

        pipeline = AudioPipeline(session_id="mock-test-001", doctor_id=None)
        pipeline.activate()  # bypass wake word

        # Mock the ASR engine to return a canned result
        from backend.speech.asr.base import TranscribeResult

        mock_result = TranscribeResult(
            text="Continue Metformin 500mg BD",
            confidence=0.92,
            engine="whisper_mock",
            audio_duration_sec=2.0,
            processing_time_sec=0.3,
        )

        with patch.object(pipeline, '_get_asr') as mock_asr_factory:
            mock_engine = AsyncMock()
            mock_engine.transcribe_streaming = AsyncMock(return_value=mock_result)
            mock_engine.transcribe = AsyncMock(return_value=mock_result)
            mock_asr_factory.return_value = mock_engine

            # Also mock noise suppressor (CPU-based but needs DeepFilterNet installed)
            with patch.object(pipeline._noise, 'enhance_async', new=AsyncMock(
                return_value=(np.zeros(16000, dtype=np.float32), -40.0)
            )):
                # Create a dummy PCM chunk
                audio = np.zeros(8000, dtype=np.float32)
                pcm_bytes = (audio * 32768).astype(np.int16).tobytes()

                # Should not raise
                await pipeline.process_chunk(pcm_bytes)

        await pipeline.close()

    @pytest.mark.asyncio
    async def test_session_stats_populated(self, test_medicines):
        from backend.speech.stream.audio_pipeline import AudioPipeline
        pipeline = AudioPipeline(session_id="stats-test-001", doctor_id=None)
        stats = pipeline.session_stats
        assert "session_id" in stats
        assert "chunks_total" in stats
        assert stats["session_id"] == "stats-test-001"
        await pipeline.close()


class TestStabilizerAndAdaptiveBuffer:
    def test_stabilizer_lcp_prefix(self):
        from backend.speech.stream.stabilizer import StreamingTranscriptStabilizer
        stabilizer = StreamingTranscriptStabilizer(min_agreement_count=2)

        # Update 1
        res1 = stabilizer.update("Patient has fever and cough")
        # Update 2 (agrees on "Patient has fever")
        res2 = stabilizer.update("Patient has fever and severe cough")

        assert "Patient" in res2.stable_prefix
        assert isinstance(res2.unstable_tail, str)

    def test_adaptive_buffer_rate_estimation(self):
        from backend.speech.stream.speech_rate import AdaptiveAudioBuffer
        buf = AdaptiveAudioBuffer()
        # Fast speech: 10 words in 2 seconds = 5 wps
        res_fast = buf.record_turn(word_count=10, duration_sec=2.0)
        assert res_fast.category == "fast"
        assert res_fast.current_buffer_ms == 300

        # Slow speech: 3 words in 3 seconds = 1 wps
        buf.reset()
        res_slow = buf.record_turn(word_count=3, duration_sec=3.0)
        assert res_slow.category == "slow"
        assert res_slow.current_buffer_ms == 700

    def test_patient_context_memory(self):
        from backend.speech.asr.patient_context import PatientContextMemory, PatientMedicalProfile
        pcm = PatientContextMemory()
        profile = PatientMedicalProfile(
            patient_id="P-999",
            active_medicines=["Metformin 500mg", "Aspirin 75mg"],
            chronic_conditions=["Type 2 Diabetes"],
            allergies=["Penicillin"]
        )
        pcm.set_profile(profile)
        hint = pcm.build_patient_prompt_hint("P-999")
        assert "Metformin" in hint
        assert "Diabetes" in hint


class TestSpeechEngineAttributes:
    def test_speech_engine_has_model_attributes(self):
        from backend.speech.engine import SpeechEngine
        engine = SpeechEngine.get()
        assert hasattr(engine, "asr")
        assert hasattr(engine, "vad")
        assert hasattr(engine, "noise_reducer")
        assert hasattr(engine, "speaker_verifier")
        assert hasattr(engine, "llm")
        assert hasattr(engine, "is_ready")

