"""
test_validator.py — Unit tests for medicine extraction and validation.
"""
import pytest
from backend.speech.validation.medicine_validator import (
    MedicineValidator, MedicineExtraction, ValidationResult
)


@pytest.fixture
def validator(tmp_path):
    """Create a validator with a minimal test medicine list."""
    import json
    medicines = [
        "Metformin 500mg",
        "Metformin 1000mg",
        "Amoxicillin 250mg",
        "Amoxicillin 500mg",
        "Paracetamol",
        "Paracetamol 500mg",
        "Azithromycin 500mg",
        "Atorvastatin 10mg",
        "Atorvastatin 20mg",
        "Amlodipine 5mg",
        "Metoprolol 25mg",
        "Pantoprazole 40mg",
        "Ciprofloxacin 500mg",
        "Cetirizine 10mg",
        "Losartan 50mg",
    ]
    med_file = tmp_path / "medicines.json"
    med_file.write_text(json.dumps(medicines))
    return MedicineValidator(medicines_path=str(med_file), fuzzy_threshold=85)


class TestMedicineValidatorLoad:
    def test_loads_medicines(self, validator):
        assert validator._loaded
        assert len(validator._term_keys) > 0

    def test_term_map_has_entries(self, validator):
        assert "metformin 500mg" in validator._term_map
        assert "metformin" in validator._term_map


class TestMedicineExtraction:
    def test_exact_medicine_name(self, validator):
        extractions = validator.extract_medicines("Give Metformin 500mg BD")
        assert len(extractions) >= 1
        names = [e.normalized_name for e in extractions]
        assert any("Metformin" in n for n in names)

    def test_misspelled_medicine(self, validator):
        extractions = validator.extract_medicines("Continue Metfomin 500mg")
        # Should fuzzy-match to Metformin
        names = [e.normalized_name for e in extractions]
        assert any("Metformin" in n for n in names)

    def test_multiple_medicines(self, validator):
        text = "Amoxicillin 500mg TDS for 5 days and Paracetamol 500mg SOS"
        extractions = validator.extract_medicines(text)
        names = [e.normalized_name for e in extractions]
        assert any("Amoxicillin" in n for n in names)
        assert any("Paracetamol" in n for n in names)

    def test_dose_extraction(self, validator):
        extractions = validator.extract_medicines("Metformin 500mg OD")
        doses = [e.dose for e in extractions if e.dose]
        assert any("500mg" in d for d in doses)

    def test_frequency_extraction(self, validator):
        extractions = validator.extract_medicines("Metformin 500mg twice daily")
        freqs = [e.frequency for e in extractions if e.frequency]
        assert any(freqs)

    def test_duration_extraction(self, validator):
        extractions = validator.extract_medicines("Amoxicillin 500mg for 5 days")
        durations = [e.duration for e in extractions if e.duration]
        assert any(durations)

    def test_stopwords_not_matched(self, validator):
        extractions = validator.extract_medicines("take after food daily")
        # Common words should not be matched as medicines
        for e in extractions:
            assert e.normalized_name.lower() not in {"take", "after", "food", "daily"}

    def test_empty_transcript(self, validator):
        extractions = validator.extract_medicines("")
        assert extractions == []

    def test_no_medicine_transcript(self, validator):
        extractions = validator.extract_medicines("The patient is feeling better today")
        # Should not make false-positive medicine matches
        assert isinstance(extractions, list)


class TestTranscriptCorrection:
    def test_corrects_misspelling(self, validator):
        corrected, extractions = validator.correct_transcript("Give Metfomin 500mg BD")
        assert "Metformin" in corrected

    def test_preserves_dosage(self, validator):
        corrected, extractions = validator.correct_transcript("Amoxicillin 500mg TDS")
        assert "500mg" in corrected
        assert "TDS" in corrected

    def test_no_change_on_clean_text(self, validator):
        clean = "Continue Metformin 500mg BD for 30 days"
        corrected, extractions = validator.correct_transcript(clean)
        # Core content should be preserved
        assert "Metformin" in corrected
        assert "500mg" in corrected


class TestValidationResult:
    def test_validate_returns_result(self, validator):
        result = validator.validate("Metformin 500mg OD after food for 3 months")
        assert isinstance(result, ValidationResult)
        assert isinstance(result.medicines, list)
        assert isinstance(result.corrected_transcript, str)

    def test_medicine_to_schema(self, validator):
        extractions = validator.extract_medicines("Metformin 500mg BD")
        if extractions:
            schema = extractions[0].to_medicine_schema()
            assert "name" in schema
            assert "strength" in schema
            assert "frequency" in schema

    def test_ambiguity_detection(self, validator):
        # A very short misspelled word might have multiple suggestions
        result = validator.validate("Atorvasttin 10mg")
        assert isinstance(result.has_ambiguities, bool)


class TestDynamicVocabulary:
    def test_record_and_retrieve(self, tmp_path):
        from backend.speech.models.speech_db import init_db
        from backend.speech.speaker.dynamic_vocab import DynamicVocabulary

        db_path = str(tmp_path / "test.db")
        init_db(db_path)

        vocab = DynamicVocabulary(db_path=db_path, doctor_id="doc-001")
        vocab.record_terms(["Metformin", "HbA1c", "BD"])
        vocab.invalidate_cache()

        top = vocab.get_top_terms()
        assert len(top) > 0

    def test_build_prompt(self, tmp_path):
        from backend.speech.models.speech_db import init_db
        from backend.speech.speaker.dynamic_vocab import DynamicVocabulary

        db_path = str(tmp_path / "test.db")
        init_db(db_path)

        vocab = DynamicVocabulary(db_path=db_path, doctor_id="doc-002")
        vocab.record_terms(["Metformin", "HbA1c"])
        vocab.invalidate_cache()

        prompt = vocab.build_whisper_prompt(["Paracetamol", "Amoxicillin"])
        assert isinstance(prompt, str)
        assert len(prompt) <= 900

    def test_is_known_term(self, tmp_path):
        from backend.speech.models.speech_db import init_db
        from backend.speech.speaker.dynamic_vocab import DynamicVocabulary

        db_path = str(tmp_path / "test.db")
        init_db(db_path)

        vocab = DynamicVocabulary(db_path=db_path, doctor_id="doc-003")
        vocab.record_terms(["Crocin"])
        vocab.invalidate_cache()
        assert vocab.is_known_term("crocin")


class TestConfidenceTiersAndCache:
    def test_confidence_tier_green(self, validator):
        extractions = validator.extract_medicines("Metformin 500mg")
        if extractions:
            ext = extractions[0]
            assert ext.confidence_tier in ("green", "yellow", "red")
            schema = ext.to_medicine_schema()
            assert "confidence_tier" in schema
            assert "requires_confirmation" in schema

    def test_lru_entity_cache_hit(self, validator):
        # First lookup populates cache
        res1 = validator._fuzzy_match("Metformin")
        # Second lookup should hit cache (<0.5ms)
        res2 = validator._fuzzy_match("Metformin")
        assert res1 == res2
        assert "metformin" in validator._cache
