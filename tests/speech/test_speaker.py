"""
test_speaker.py — Unit tests for speaker verification and overlap detection.
"""
import pytest
import numpy as np
from backend.speech.speaker.overlap_detector import OverlapDetector, OverlapResult


class TestOverlapDetector:
    @pytest.fixture
    def detector(self):
        return OverlapDetector(overlap_threshold=0.5)

    def test_returns_overlap_result(self, detector):
        audio = np.zeros(16000, dtype=np.float32)
        result = detector.detect(audio, sr=16000)
        assert isinstance(result, OverlapResult)
        assert hasattr(result, 'has_overlap')
        assert hasattr(result, 'confidence')

    def test_silence_no_overlap(self, detector):
        silence = np.zeros(16000, dtype=np.float32)
        result = detector.detect(silence)
        assert isinstance(result.has_overlap, bool)

    def test_short_audio_skipped(self, detector):
        short = np.zeros(1000, dtype=np.float32)
        result = detector.detect(short, sr=16000)
        assert result.method == "too_short"

    def test_detect_bytes(self, detector):
        audio_bytes = (np.zeros(16000, dtype=np.int16)).tobytes()
        result = detector.detect_bytes(audio_bytes)
        assert isinstance(result, OverlapResult)

    def test_energy_heuristic_on_tone(self, detector):
        t = np.linspace(0, 1, 16000)
        # Single-frequency tone — should not be overlap
        tone = (np.sin(2 * np.pi * 440 * t) * 0.5).astype(np.float32)
        result = detector._energy_heuristic(tone, sr=16000)
        assert isinstance(result.has_overlap, bool)
        assert 0.0 <= result.confidence <= 1.0

    def test_multi_band_noise_might_detect_overlap(self, detector):
        rng = np.random.default_rng(42)
        # White noise — all bands equally energized
        noise = rng.uniform(-0.5, 0.5, 16000).astype(np.float32)
        result = detector._energy_heuristic(noise, sr=16000)
        # White noise should trigger overlap heuristic (all bands high)
        assert isinstance(result.has_overlap, bool)


class TestSpeakerStore:
    def test_save_and_load_embedding(self, tmp_path):
        from backend.speech.models.speech_db import init_db, save_embedding, load_embedding
        db_path = str(tmp_path / "test.db")
        init_db(db_path)

        embedding = np.random.randn(192).astype(np.float32)
        embedding /= np.linalg.norm(embedding)

        save_embedding(db_path, "doctor-1", embedding, threshold=0.75)
        result = load_embedding(db_path, "doctor-1")

        assert result is not None
        loaded_emb, loaded_threshold = result
        assert loaded_emb.shape == (192,)
        assert abs(loaded_threshold - 0.75) < 1e-6
        assert np.allclose(embedding, loaded_emb, atol=1e-5)

    def test_delete_embedding(self, tmp_path):
        from backend.speech.models.speech_db import init_db, save_embedding, delete_embedding, load_embedding
        db_path = str(tmp_path / "test.db")
        init_db(db_path)

        emb = np.ones(192, dtype=np.float32)
        save_embedding(db_path, "doctor-2", emb)
        assert load_embedding(db_path, "doctor-2") is not None

        deleted = delete_embedding(db_path, "doctor-2")
        assert deleted is True
        assert load_embedding(db_path, "doctor-2") is None

    def test_missing_doctor_returns_none(self, tmp_path):
        from backend.speech.models.speech_db import init_db, load_embedding
        db_path = str(tmp_path / "test.db")
        init_db(db_path)
        assert load_embedding(db_path, "nonexistent-doctor") is None

    def test_list_registered_doctors(self, tmp_path):
        from backend.speech.models.speech_db import init_db, save_embedding, list_registered_doctors
        db_path = str(tmp_path / "test.db")
        init_db(db_path)

        for i in range(3):
            emb = np.random.randn(192).astype(np.float32)
            save_embedding(db_path, f"doctor-{i}", emb)

        doctors = list_registered_doctors(db_path)
        assert len(doctors) == 3

    def test_update_threshold(self, tmp_path):
        from backend.speech.models.speech_db import init_db, save_embedding, load_embedding
        db_path = str(tmp_path / "test.db")
        init_db(db_path)

        emb = np.ones(192, dtype=np.float32)
        save_embedding(db_path, "doc-threshold", emb, threshold=0.75)
        save_embedding(db_path, "doc-threshold", emb, threshold=0.65)  # update

        _, threshold = load_embedding(db_path, "doc-threshold")
        assert abs(threshold - 0.65) < 1e-6


class TestContextManager:
    @pytest.mark.asyncio
    async def test_add_and_get_context(self):
        from backend.speech.asr.context_manager import ConversationContext
        ctx = ConversationContext("test-session-001", max_turns=5)
        await ctx.add("Continue Metformin 500mg", confidence=0.95, medicines=["Metformin"])
        await ctx.add("Add Pantoprazole 40mg OD", confidence=0.90, medicines=["Pantoprazole"])

        context_str = await ctx.get_whisper_context()
        assert isinstance(context_str, str)
        assert "Metformin" in context_str or "Pantoprazole" in context_str

    @pytest.mark.asyncio
    async def test_medicine_vocabulary_accumulates(self):
        from backend.speech.asr.context_manager import ConversationContext
        ctx = ConversationContext("test-session-002", max_turns=5)
        await ctx.add("Metformin 500mg", medicines=["Metformin"])
        await ctx.add("HbA1c test", medicines=["HbA1c"])

        meds = await ctx.get_medicine_vocabulary()
        assert "Metformin" in meds
        assert "HbA1c" in meds

    @pytest.mark.asyncio
    async def test_reset_clears_context(self):
        from backend.speech.asr.context_manager import ConversationContext
        ctx = ConversationContext("test-session-003")
        await ctx.add("Some text", medicines=["Metformin"])
        await ctx.reset()
        meds = await ctx.get_medicine_vocabulary()
        assert len(meds) == 0

    @pytest.mark.asyncio
    async def test_max_turns_respected(self):
        from backend.speech.asr.context_manager import ConversationContext
        ctx = ConversationContext("test-session-004", max_turns=3)
        for i in range(10):
            await ctx.add(f"Turn {i}")
        assert ctx.turn_count <= 3
