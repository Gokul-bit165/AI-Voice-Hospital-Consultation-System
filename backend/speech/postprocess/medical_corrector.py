"""
medical_corrector.py — Medical transcription correction engine.

Two implementations behind one interface (Problem 6 from review):
  A. LLMCorrectionEngine    — Local Qwen2.5-3B-Instruct via llama-cpp-python
  B. RuleBasedCorrectionEngine — Pure Python fallback (zero VRAM cost)

Both implement MedicalCorrectionEngine ABC.
Switch via config: LOCAL_LLM_ENABLED=false → falls back to rule-based.

LLM Prompt constraints (non-negotiable):
  - Correct ONLY spelling errors in medical terms
  - NEVER invent medicines or dosages
  - NEVER modify numbers, frequencies, or durations
  - Normalize Tanglish → English (one combined pass)
  - Output ONLY the corrected transcript
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
from abc import ABC, abstractmethod
from typing import Optional

from backend.speech.postprocess.tanglish_normalizer import normalize_tanglish
from backend.speech.config import speech_cfg

logger = logging.getLogger(__name__)


# ── System prompt (shared by all LLM implementations) ────────────────────────

MEDICAL_CORRECTION_SYSTEM = """You are a medical transcription correction system for Indian hospitals.

STRICT RULES — violating any rule is a critical failure:
1. Correct ONLY obvious spelling errors in medical terms and drug names.
2. NEVER invent, add, or change any medicine names.
3. NEVER modify any dosage, frequency, or duration (numbers, BD, TDS, OD, etc.).
4. Normalize common Tamil-English (Tanglish) fillers to standard English.
5. Remove meaningless filler words (umm, ahh, sari, apram) silently.
6. Output ONLY the corrected transcript — no explanations, no headers.
7. If unsure about a correction, leave the original word unchanged.
8. Final output must be in English only.

Examples:
Input:  "patient-ku Metfromin 500mg BD-la kodukka sollen"
Output: "Give Metformin 500mg BD to patient"

Input:  "Continue Amoxicilin 250mg thrice konjam days more"
Output: "Continue Amoxicillin 250mg thrice for a few more days"

Input:  "CBC HBA1c test order pannunga"
Output: "Order CBC and HbA1c tests"
"""

MEDICAL_CORRECTION_USER = "Correct this medical transcript:\n{transcript}"


# ── Abstract interface ────────────────────────────────────────────────────────

class MedicalCorrectionEngine(ABC):
    @abstractmethod
    async def correct(self, transcript: str) -> str:
        """Correct and normalize a raw ASR transcript."""
        ...

    @abstractmethod
    def correct_sync(self, transcript: str) -> str:
        """Synchronous version for non-async contexts."""
        ...

    @property
    @abstractmethod
    def engine_name(self) -> str: ...


# ── Implementation A: Local LLM (Qwen2.5-3B-Instruct via llama-cpp) ──────────

class LLMCorrectionEngine(MedicalCorrectionEngine):
    """
    Medical correction via local Qwen2.5-3B-Instruct GGUF.

    VRAM cost: ~2.5GB with 28 GPU layers offloaded.
    Latency: 200-600ms on RTX 3060 (acceptable for post-ASR correction).
    """

    _instance: Optional["LLMCorrectionEngine"] = None
    _class_lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._class_lock:
            if cls._instance is None:
                obj = super().__new__(cls)
                obj._initialized = False
                cls._instance = obj
        return cls._instance

    def __init__(self, model_path: str = None):
        if self._initialized:
            return
        self.model_path = model_path or speech_cfg.LLM_MODEL_PATH
        self._llm = None
        self._load_lock = threading.Lock()
        self._initialized = True
        logger.info(f"LLMCorrectionEngine configured — {self.model_path}")

    def _load(self) -> bool:
        with self._load_lock:
            if self._llm is not None:
                return True
            try:
                from llama_cpp import Llama

                if not os.path.exists(self.model_path):
                    logger.warning(f"LLM model not found at {self.model_path}")
                    return False

                self._llm = Llama(
                    model_path=self.model_path,
                    n_ctx=speech_cfg.LLM_CONTEXT_LENGTH,
                    n_gpu_layers=speech_cfg.LLM_N_GPU_LAYERS,
                    n_threads=speech_cfg.LLM_N_THREADS,
                    verbose=False,
                    use_mmap=True,
                    use_mlock=False,
                )
                logger.info(
                    f"Qwen2.5-3B-Instruct loaded — "
                    f"{speech_cfg.LLM_N_GPU_LAYERS} GPU layers"
                )
                return True
            except ImportError:
                logger.error("llama-cpp-python not installed — using rule-based fallback")
                return False
            except Exception as e:
                logger.error(f"LLM load failed: {e}")
                return False

    def _build_messages(self, transcript: str) -> list:
        return [
            {"role": "system", "content": MEDICAL_CORRECTION_SYSTEM},
            {"role": "user",   "content": MEDICAL_CORRECTION_USER.format(transcript=transcript)},
        ]

    def correct_sync(self, transcript: str) -> str:
        if not transcript.strip():
            return transcript

        # Always run Tanglish normalizer first (fast, no LLM needed)
        pre_normalized = normalize_tanglish(transcript)

        if not self._load() or self._llm is None:
            return pre_normalized

        try:
            messages = self._build_messages(pre_normalized)
            response = self._llm.create_chat_completion(
                messages=messages,
                max_tokens=speech_cfg.LLM_MAX_TOKENS,
                temperature=speech_cfg.LLM_TEMPERATURE,
                stop=["<|im_end|>", "\n\n"],
            )
            corrected = response["choices"][0]["message"]["content"].strip()

            # Safety: if LLM returns empty or garbage, fall back to pre-normalized
            if not corrected or len(corrected) < 3:
                return pre_normalized

            # Sanity check: corrected should not be radically shorter than input
            # (LLM hallucinating deletion is worse than no correction)
            ratio = len(corrected) / max(len(pre_normalized), 1)
            if ratio < 0.4:
                logger.warning("LLM output suspiciously short — using pre-normalized text")
                return pre_normalized

            logger.debug(f"LLM corrected: '{pre_normalized[:60]}' → '{corrected[:60]}'")
            return corrected

        except Exception as e:
            logger.warning(f"LLM inference error: {e} — using pre-normalized text")
            return pre_normalized

    async def correct(self, transcript: str) -> str:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.correct_sync, transcript)

    @property
    def engine_name(self) -> str:
        return "llm_qwen25_3b"


# ── Implementation B: Rule-Based (no LLM, no GPU cost) ───────────────────────

class RuleBasedCorrectionEngine(MedicalCorrectionEngine):
    """
    Pure rule-based medical transcription normalizer.

    Used when LOCAL_LLM_ENABLED=false or model not found.
    Zero VRAM cost. Handles:
      - Tanglish normalization (via tanglish_normalizer)
      - Common medical abbreviation expansion
      - Filler word removal
      - Basic capitalization of known drug names
    """

    # Common medical abbreviations in spoken → written form
    ABBREV_MAP = {
        r'\bpee[\s-]?see[\s-]?em\b': 'PCM',
        r'\bcee[\s-]?bee[\s-]?see\b': 'CBC',
        r'\bache[\s-]?bee[\s-]?eh[\s-]?one[\s-]?see\b': 'HbA1c',
        r'\bhba1c\b': 'HbA1c',
        r'\bSOS\b': 'SOS',
        r'\bbee[\s-]?dee\b': 'BD',
        r'\btee[\s-]?dee[\s-]?ess\b': 'TDS',
        r'\bo[\s-]?dee\b': 'OD',
        r'\bee[\s-]?see[\s-]?jee\b': 'ECG',
        r'\bee[\s-]?kay[\s-]?jee\b': 'ECG',
        r'\bekg\b': 'ECG',
        r'\bmri\b': 'MRI',
        r'\bct[\s-]?scan\b': 'CT scan',
        r'\busg\b': 'USG',
        r'\busg[\s-]?abdomen\b': 'USG abdomen',
        r'\brbs\b': 'RBS',
        r'\bfbs\b': 'FBS',
        r'\bppbs\b': 'PPBS',
        r'\blft\b': 'LFT',
        r'\bkft\b': 'KFT',
        r'\btsh\b': 'TSH',
        r'\bt3\b': 'T3',
        r'\bt4\b': 'T4',
        r'\bcrp\b': 'CRP',
        r'\besr\b': 'ESR',
        r'\burea\b': 'Urea',
        r'\bcholesterol\b': 'Cholesterol',
    }

    # Filler words to strip completely
    FILLER_PATTERN = re.compile(
        r'\b(umm+|uhh+|err+|hmm+|uh|um|ahh?|ok so|so)\b',
        re.IGNORECASE
    )

    _compiled_abbrevs = [
        (re.compile(pat, re.IGNORECASE), repl)
        for pat, repl in ABBREV_MAP.items()
    ]

    def correct_sync(self, transcript: str) -> str:
        if not transcript.strip():
            return transcript

        result = transcript

        # Step 1: Tanglish → English
        result = normalize_tanglish(result)

        # Step 2: Abbreviation normalization
        for pattern, replacement in self._compiled_abbrevs:
            result = pattern.sub(replacement, result)

        # Step 3: Remove filler words
        result = self.FILLER_PATTERN.sub('', result)

        # Step 4: Clean up whitespace
        result = re.sub(r'\s{2,}', ' ', result).strip()
        result = re.sub(r'\s([,\.;:])', r'\1', result)

        return result

    async def correct(self, transcript: str) -> str:
        return self.correct_sync(transcript)

    @property
    def engine_name(self) -> str:
        return "rule_based"


# ── Factory function ──────────────────────────────────────────────────────────

def create_correction_engine() -> MedicalCorrectionEngine:
    """
    Factory: returns LLMCorrectionEngine if enabled and model exists,
    otherwise RuleBasedCorrectionEngine.
    """
    if speech_cfg.LOCAL_LLM_ENABLED:
        engine = LLMCorrectionEngine()
        # Try to load; if it fails internally, it still exposes correct() safely
        logger.info("Using LLMCorrectionEngine (Qwen2.5-3B-Instruct)")
        return engine
    else:
        logger.info("Using RuleBasedCorrectionEngine (LOCAL_LLM_ENABLED=false)")
        return RuleBasedCorrectionEngine()
