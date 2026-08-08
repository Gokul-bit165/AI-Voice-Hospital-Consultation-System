"""
patient_context.py — Patient Context Memory for ASR Biasing (Priority 6).

Problem solved:
  Doctor says "Continue same medicine..." or dictates ambiguous brand names.
  Without patient context, generic STT may transcribe incorrectly or hallucinate.

Solution:
  Loads active patient medical context:
    - Active prescriptions (e.g. Metformin 500mg, Atorvastatin 10mg)
    - Known chronic conditions (e.g. Type 2 Diabetes Mellitus, Hypertension)
    - Allergies (e.g. Penicillin)
  Injects active patient medications into Whisper's initial_prompt and vocabulary bias.
  Strict constraint: NEVER hallucinate. Only uses retrieved context to improve recognition accuracy.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Optional

logger = logging.getLogger(__name__)


@dataclass
class PatientMedicalProfile:
    patient_id: str
    active_medicines: List[str] = field(default_factory=list)
    chronic_conditions: List[str] = field(default_factory=list)
    allergies: List[str] = field(default_factory=list)
    recent_visit_notes: str = ""

    def to_prompt_hint(self) -> str:
        """Convert patient profile into a concise ASR prompt hint."""
        hints = []
        if self.active_medicines:
            hints.append("Current active medications: " + ", ".join(self.active_medicines))
        if self.chronic_conditions:
            hints.append("Conditions: " + ", ".join(self.chronic_conditions))
        if self.allergies:
            hints.append("Allergies: " + ", ".join(self.allergies))
        return "; ".join(hints)


class PatientContextMemory:
    """
    Patient context loader and prompt builder.
    """

    def __init__(self):
        self._cache: dict[str, PatientMedicalProfile] = {}

    def set_profile(self, profile: PatientMedicalProfile) -> None:
        self._cache[profile.patient_id] = profile
        logger.info(
            f"Loaded patient context for patient_id={profile.patient_id}: "
            f"{len(profile.active_medicines)} active meds"
        )

    def get_profile(self, patient_id: str) -> Optional[PatientMedicalProfile]:
        return self._cache.get(patient_id)

    def build_patient_prompt_hint(self, patient_id: Optional[str]) -> str:
        if not patient_id or patient_id not in self._cache:
            return ""
        profile = self._cache[patient_id]
        return profile.to_prompt_hint()

    def clear(self, patient_id: Optional[str] = None) -> None:
        if patient_id:
            self._cache.pop(patient_id, None)
        else:
            self._cache.clear()


# Global registry instance
patient_context_memory = PatientContextMemory()
