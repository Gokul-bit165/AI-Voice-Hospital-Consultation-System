import sys
import os
import pytest

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from backend.app.services.voice import correct_medicine_names, MEDICINES_LIST

def test_medicines_loaded():
    assert len(MEDICINES_LIST) > 1000, f"Expected > 1000 medicines, found {len(MEDICINES_LIST)}"
    print(f"\nSUCCESS: Loaded {len(MEDICINES_LIST)} reference hospital medicines.")

def test_autocorrect_misspellings():
    test_cases = [
        ("Take paracestamol 500mg twice daily after food", "Paracetamol"),
        ("Prescribe amoxcillin 250mg thrice daily for 5 days", "Amoxicillin"),
        ("Give anoblis cream for skin application", "ANOBLISS"),
        ("Start patient on anzop-dsr once in morning", "ANZOP"),
    ]

    for raw_input, expected_keyword in test_cases:
        raw, corrected = correct_medicine_names(raw_input)
        print(f"\nRaw input:       '{raw_input}'")
        print(f"Corrected text:  '{corrected}'")
        assert expected_keyword.lower() in corrected.lower(), f"Expected '{expected_keyword}' in '{corrected}'"

if __name__ == "__main__":
    test_medicines_loaded()
    test_autocorrect_misspellings()
    print("\nALL VERIFICATION TESTS PASSED SUCCESSFULLY!")
