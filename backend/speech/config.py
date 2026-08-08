"""
SpeechConfig — single source of truth for every tunable parameter
in the speech pipeline. All values can be overridden via environment
variables or /config/speech_config.yaml.
"""
from __future__ import annotations

import os
import yaml
from typing import Literal, Optional
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _load_yaml() -> dict:
    """Load optional YAML config, return empty dict if missing."""
    yaml_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "config", "speech_config.yaml"
    )
    if os.path.exists(yaml_path):
        with open(yaml_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    return {}


class SpeechConfig(BaseSettings):
    """
    Pydantic v2 settings for the local speech engine.
    Environment variables take precedence over YAML defaults.
    """

    # ── Service ──────────────────────────────────────────────────────────────
    SPEECH_HOST: str = Field(default="0.0.0.0")
    SPEECH_PORT: int = Field(default=8001)
    SPEECH_LOG_LEVEL: str = Field(default="info")

    # ── JWT (mirrors main backend for WS auth) ────────────────────────────────
    JWT_SECRET_KEY: str = Field(default="supersecretjwtkeyforhospitalvoiceai1234567890!")
    JWT_ALGORITHM: str = Field(default="HS256")

    # ── Model paths ───────────────────────────────────────────────────────────
    MODELS_DIR: str = Field(default="/models")
    WHISPER_MODEL_DIR: str = Field(default="/models/whisper")
    SPEAKER_MODEL_DIR: str = Field(default="/models/speaker")
    DEEPFILTER_MODEL_DIR: str = Field(default="/models/deepfilter")
    LLM_MODEL_PATH: str = Field(default="/models/llm/qwen2.5-3b-instruct.Q4_K_M.gguf")
    PYANNOTE_MODEL_DIR: str = Field(default="/models/pyannote")

    # ── ASR ──────────────────────────────────────────────────────────────────
    ASR_ENGINE: Literal["whisper", "qwen"] = Field(default="whisper")
    WHISPER_MODEL: str = Field(default="large-v3")
    WHISPER_COMPUTE_TYPE: Literal["float16", "int8_float16", "int8"] = Field(default="float16")
    WHISPER_DEVICE: str = Field(default="cuda")
    WHISPER_BEAM_SIZE: int = Field(default=5)
    WHISPER_BEAM_SIZE_HIGH: int = Field(default=10)   # used on low-confidence re-decode
    WHISPER_CHUNK_MS: int = Field(default=500)        # streaming chunk size
    WHISPER_CONTEXT_TOKENS: int = Field(default=224)  # rolling context window
    WHISPER_LANGUAGE: str = Field(default="en")
    WHISPER_TASK: Literal["transcribe", "translate"] = Field(default="transcribe")
    WHISPER_NUM_WORKERS: int = Field(default=2)       # CTranslate2 parallel CPU workers

    # ── Confidence gating ────────────────────────────────────────────────────
    CONFIDENCE_LOW_THRESHOLD: float = Field(default=0.70)   # re-decode below this
    CONFIDENCE_REJECT_THRESHOLD: float = Field(default=0.40) # discard below this
    REDECODE_ENABLED: bool = Field(default=True)

    # ── VAD (Silero) ─────────────────────────────────────────────────────────
    VAD_ENABLED: bool = Field(default=True)
    VAD_THRESHOLD: float = Field(default=0.50)
    VAD_FRAME_MS: int = Field(default=30)             # 30ms frames
    VAD_MIN_SPEECH_MS: int = Field(default=250)       # ignore < 250ms blips
    VAD_MAX_SILENCE_MS: int = Field(default=1500)     # end-of-sentence silence
    VAD_MERGE_PAUSE_MS: int = Field(default=800)      # merge across short pauses (hospital dictation)
    VAD_SAMPLE_RATE: int = Field(default=16000)

    # ── Wake word ────────────────────────────────────────────────────────────
    WAKE_WORD_ENABLED: bool = Field(default=True)
    WAKE_WORDS_START: list[str] = Field(
        default=["consultation started", "start listening", "start recording", "hello doctor"]
    )
    WAKE_WORDS_STOP: list[str] = Field(
        default=["generate prescription", "stop listening", "end consultation", "done"]
    )

    # ── Noise suppression (DeepFilterNet) ────────────────────────────────────
    NOISE_REDUCTION_ENABLED: bool = Field(default=True)
    DEEPFILTER_ATTEN_LIM: float = Field(default=100.0)  # dB attenuation limit
    DEEPFILTER_DEVICE: str = Field(default="cpu")        # CPU to save VRAM

    # ── Audio quality monitor ────────────────────────────────────────────────
    AUDIO_QUALITY_ENABLED: bool = Field(default=True)
    AUDIO_CLIPPING_THRESHOLD: float = Field(default=0.95)  # normalized amplitude
    AUDIO_SNR_WARN_DB: float = Field(default=15.0)          # warn if SNR < 15 dB
    AUDIO_MIN_RMS_DB: float = Field(default=-50.0)          # too quiet

    # ── Speaker verification (ECAPA-TDNN) ────────────────────────────────────
    SPEAKER_VERIFY_ENABLED: bool = Field(default=True)
    SPEAKER_DEFAULT_THRESHOLD: float = Field(default=0.75)
    SPEAKER_MIN_AUDIO_SEC: float = Field(default=2.0)   # min chunk to verify
    SPEAKER_ENROLL_SEC: float = Field(default=20.0)     # enrollment recording length
    SPEAKER_DEVICE: str = Field(default="cuda")

    # ── Overlap detection (Pyannote) ─────────────────────────────────────────
    OVERLAP_DETECTION_ENABLED: bool = Field(default=True)
    OVERLAP_MIN_SPEAKERS: int = Field(default=1)
    OVERLAP_MAX_SPEAKERS: int = Field(default=4)
    OVERLAP_THRESHOLD: float = Field(default=0.5)       # confidence to flag overlap

    # ── Dynamic doctor vocabulary ─────────────────────────────────────────────
    DYNAMIC_VOCAB_ENABLED: bool = Field(default=True)
    DYNAMIC_VOCAB_MAX_PER_DOCTOR: int = Field(default=200)
    DYNAMIC_VOCAB_DECAY_DAYS: int = Field(default=30)   # forget unused terms

    # ── Medical post-processor ────────────────────────────────────────────────
    LOCAL_LLM_ENABLED: bool = Field(default=True)
    LLM_CONTEXT_LENGTH: int = Field(default=2048)
    LLM_MAX_TOKENS: int = Field(default=512)
    LLM_TEMPERATURE: float = Field(default=0.0)         # deterministic
    LLM_N_GPU_LAYERS: int = Field(default=28)           # offload layers to GPU
    LLM_N_THREADS: int = Field(default=4)

    # ── Medicine validation ───────────────────────────────────────────────────
    MEDICINE_JSON_PATH: str = Field(default="/app/data/medicines.json")
    MEDICINE_FUZZY_THRESHOLD: int = Field(default=90)   # RapidFuzz score
    MEDICINE_MAX_SUGGESTIONS: int = Field(default=3)

    # ── Rolling context memory ────────────────────────────────────────────────
    CONTEXT_MEMORY_TURNS: int = Field(default=10)       # last N transcript segments
    CONTEXT_MEMORY_ENABLED: bool = Field(default=True)

    # ── Streaming pipeline ────────────────────────────────────────────────────
    PIPELINE_QUEUE_SIZE: int = Field(default=20)
    PIPELINE_SAMPLE_RATE: int = Field(default=16000)
    PIPELINE_CHANNELS: int = Field(default=1)
    PIPELINE_BIT_DEPTH: int = Field(default=16)

    # ── GPU / performance ─────────────────────────────────────────────────────
    CUDA_STREAM_ASR: int = Field(default=0)    # CUDA stream index for Whisper
    CUDA_STREAM_SPEAKER: int = Field(default=1) # CUDA stream index for speaker
    GPU_WARMUP_ENABLED: bool = Field(default=True)
    PINNED_MEMORY_ENABLED: bool = Field(default=True)
    GPU_FALLBACK_TO_BUFFERED: bool = Field(default=True)  # if GPU OOM → buffer mode

    # ── Storage ───────────────────────────────────────────────────────────────
    SPEECH_DB_PATH: str = Field(default="/app/data/speech.db")
    SPEAKER_EMBEDDINGS_DIR: str = Field(default="/app/data/embeddings")

    # ── Deployment Mode ───────────────────────────────────────────────────────
    HOSPITAL_DEPLOYMENT_MODE: Literal["clinic_single", "hospital_medium", "hospital_large"] = Field(
        default="hospital_medium"
    )

    # ── VRAM Management ──────────────────────────────────────────────────────
    VRAM_CRITICAL_PCT: float = Field(default=90.0)  # unload LLM at >90% VRAM
    VRAM_RELOAD_PCT: float = Field(default=75.0)    # reload LLM when VRAM <75%
    VRAM_CHECK_INTERVAL_SEC: float = Field(default=2.0)

    # ── Rate Limiting & Security ──────────────────────────────────────────────
    RATE_LIMIT_RPS: float = Field(default=20.0)
    RATE_LIMIT_BURST: float = Field(default=40.0)
    ENCRYPT_EMBEDDINGS_AT_REST: bool = Field(default=True)

    # ── Adaptive Audio Buffer ─────────────────────────────────────────────────
    ADAPTIVE_BUFFER_ENABLED: bool = Field(default=True)
    MIN_CHUNK_MS: int = Field(default=300)   # fast speech
    MAX_CHUNK_MS: int = Field(default=700)   # slow speech

    # ── Multi-Embedding Speaker Verification ────────────────────────────────
    MAX_SPEAKER_PROFILES_PER_DOCTOR: int = Field(default=10)
    SPEAKER_MAJORITY_VOTE_RATIO: float = Field(default=0.5)

    # ── Entity Caching & Confidence ──────────────────────────────────────────
    ENTITY_CACHE_SIZE: int = Field(default=500)
    ENTITY_CACHE_TTL_SEC: int = Field(default=3600)
    CONFIDENCE_GREEN_THRESHOLD: float = Field(default=0.85)
    CONFIDENCE_YELLOW_THRESHOLD: float = Field(default=0.70)

    # ── CORS ─────────────────────────────────────────────────────────────────
    SPEECH_CORS_ORIGINS: list[str] = Field(
        default=["http://localhost:3000", "http://127.0.0.1:3000", "http://localhost:8000"]
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore"
    )

    @classmethod
    def from_yaml_and_env(cls) -> "SpeechConfig":
        """Load from YAML first, then let env vars override."""
        yaml_data = _load_yaml()
        return cls(**yaml_data)


# Global singleton — import this everywhere
speech_cfg = SpeechConfig.from_yaml_and_env()
