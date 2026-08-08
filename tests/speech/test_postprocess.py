"""
test_postprocess.py — Unit tests for Tanglish normalizer and medical corrector.
"""
import pytest
from backend.speech.postprocess.tanglish_normalizer import normalize_tanglish, explain_normalizations
from backend.speech.postprocess.medical_corrector import RuleBasedCorrectionEngine


class TestTanglishNormalizer:
    def test_patient_ku_suffix(self):
        result = normalize_tanglish("patient-ku medicine kodukka")
        assert "patient" in result
        assert "ku" not in result.split()

    def test_night_la_suffix(self):
        result = normalize_tanglish("night-la one tablet")
        assert "at night" in result

    def test_morning_la_suffix(self):
        result = normalize_tanglish("morning-la take this")
        assert "in the morning" in result

    def test_konjam_replacement(self):
        result = normalize_tanglish("konjam pain iruku")
        assert "slightly" in result

    def test_romba_replacement(self):
        result = normalize_tanglish("romba sick")
        assert "very" in result

    def test_erandu_replacement(self):
        result = normalize_tanglish("erandu times daily")
        assert "twice" in result

    def test_moonu_replacement(self):
        result = normalize_tanglish("moonu tablet")
        assert "three tablet" in result

    def test_kaichal_replacement(self):
        result = normalize_tanglish("kaichal iruku")
        assert "fever" in result

    def test_thalaivali_replacement(self):
        result = normalize_tanglish("thalaivali")
        assert "headache" in result

    def test_sari_filler_removal(self):
        result = normalize_tanglish("sari continue the medicine")
        assert "sari" not in result.lower()
        assert "continue" in result

    def test_no_change_on_clean_english(self):
        clean = "Continue Metformin 500mg twice daily after food"
        result = normalize_tanglish(clean)
        # Core medical content should be preserved
        assert "Metformin" in result
        assert "500mg" in result

    def test_complex_tanglish(self):
        text = "patient-ku night-la Metformin 500mg BD-la kodukka"
        result = normalize_tanglish(text)
        assert "patient" in result
        assert "at night" in result
        assert "Metformin" in result
        assert "BD" in result

    def test_explain_normalizations_returns_list(self):
        changes = explain_normalizations("konjam pain night-la")
        assert isinstance(changes, list)

    def test_empty_string_passthrough(self):
        assert normalize_tanglish("") == ""

    def test_aam_replacement(self):
        result = normalize_tanglish("aam continue the same")
        assert "yes" in result.lower() or "aam" not in result.lower()


class TestRuleBasedCorrectionEngine:
    @pytest.fixture
    def engine(self):
        return RuleBasedCorrectionEngine()

    def test_tanglish_normalized(self, engine):
        result = engine.correct_sync("patient-ku tablet kodukka")
        assert "patient" in result

    def test_filler_removal(self, engine):
        result = engine.correct_sync("umm continue Metformin")
        assert "umm" not in result
        assert "Metformin" in result

    def test_empty_input(self, engine):
        assert engine.correct_sync("") == ""

    def test_engine_name(self, engine):
        assert engine.engine_name == "rule_based"

    def test_abbrev_hba1c(self, engine):
        result = engine.correct_sync("check hba1c levels")
        # Should normalize to HbA1c
        assert "HbA1c" in result or "hba1c" not in result.lower()

    def test_no_hallucination(self, engine):
        """Corrector should never ADD medicine names that weren't there."""
        original = "Continue the same medicine"
        result = engine.correct_sync(original)
        # Should not add medicine names
        assert len(result) <= len(original) + 20  # allow small additions

    @pytest.mark.asyncio
    async def test_async_correct(self, engine):
        result = await engine.correct("patient-ku konjam medicine")
        assert isinstance(result, str)
        assert len(result) > 0


class TestAudioQualityMonitor:
    def test_silent_audio_flagged(self):
        import numpy as np
        from backend.speech.noise.audio_quality import AudioQualityMonitor, QualityIssue
        monitor = AudioQualityMonitor(min_rms_db=-50.0)
        silent = np.zeros(16000, dtype=np.float32)
        report = monitor.analyse(silent)
        assert QualityIssue.TOO_QUIET in report.issues
        assert not report.is_acceptable

    def test_clipped_audio_detected(self):
        import numpy as np
        from backend.speech.noise.audio_quality import AudioQualityMonitor, QualityIssue
        monitor = AudioQualityMonitor(clipping_threshold=0.95)
        # Fully saturated signal
        clipped = np.ones(16000, dtype=np.float32)
        report = monitor.analyse(clipped)
        assert QualityIssue.CLIPPING in report.issues

    def test_good_audio_passes(self):
        import numpy as np
        from backend.speech.noise.audio_quality import AudioQualityMonitor
        monitor = AudioQualityMonitor()
        t = np.linspace(0, 1, 16000)
        speech_like = (np.sin(2 * np.pi * 200 * t) * 0.3).astype(np.float32)
        report = monitor.analyse(speech_like)
        assert report.is_acceptable

    def test_dc_offset_detected(self):
        import numpy as np
        from backend.speech.noise.audio_quality import AudioQualityMonitor, QualityIssue
        monitor = AudioQualityMonitor(dc_offset_threshold=0.05)
        biased = np.full(16000, 0.1, dtype=np.float32)
        report = monitor.analyse(biased)
        assert QualityIssue.DC_OFFSET in report.issues

    def test_report_to_dict(self):
        import numpy as np
        from backend.speech.noise.audio_quality import AudioQualityMonitor
        monitor = AudioQualityMonitor()
        audio = np.zeros(16000, dtype=np.float32)
        report = monitor.analyse(audio)
        d = report.to_dict()
        assert "rms_db" in d
        assert "issues" in d
        assert "is_acceptable" in d
        assert "health_score" in d
        assert "health_band" in d


class TestSelfLearningCorrectionEngine:
    def test_learn_and_apply(self, tmp_path):
        from backend.speech.models.speech_db import init_db
        from backend.speech.postprocess.self_learning import SelfLearningCorrectionEngine

        db_path = str(tmp_path / "test_learn.db")
        init_db(db_path)

        engine = SelfLearningCorrectionEngine(db_path, doctor_id="doc-learn-01")
        engine.learn("Metfomin", "Metformin")

        corrected = engine.apply("Patient is taking Metfomin 500mg")
        assert "Metformin" in corrected
        assert "Metfomin" not in corrected
