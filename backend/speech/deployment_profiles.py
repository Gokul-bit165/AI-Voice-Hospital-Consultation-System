"""
deployment_profiles.py — Pre-configured deployment modes for real hospital environments.

Modes:
  1. clinic_single    — Single doctor clinic (1 GPU stream, low latency, 500MB headroom)
  2. hospital_medium  — Medium OPD / Poly-clinic (5 concurrent doctor streams, adaptive VRAM)
  3. hospital_large   — Large Enterprise Hospital (20 concurrent streams, high throughput)

Applies optimal thread pools, queue sizes, VRAM thresholds, and beam settings automatically.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, Literal

logger = logging.getLogger(__name__)


@dataclass
class DeploymentProfile:
    name: str
    max_concurrent_sessions: int
    pipeline_queue_size: int
    whisper_beam_size: int
    whisper_num_workers: int
    llm_vram_offload_layers: int
    vram_critical_pct: float
    vram_reload_pct: float
    speech_buffer_ms: int
    description: str


PROFILES: Dict[str, DeploymentProfile] = {
    "clinic_single": DeploymentProfile(
        name="clinic_single",
        max_concurrent_sessions=1,
        pipeline_queue_size=10,
        whisper_beam_size=5,
        whisper_num_workers=2,
        llm_vram_offload_layers=28,
        vram_critical_pct=92.0,
        vram_reload_pct=80.0,
        speech_buffer_ms=400,
        description="Single doctor OPD clinic — Lowest latency, full LLM offload",
    ),
    "hospital_medium": DeploymentProfile(
        name="hospital_medium",
        max_concurrent_sessions=5,
        pipeline_queue_size=20,
        whisper_beam_size=4,
        whisper_num_workers=4,
        llm_vram_offload_layers=24,
        vram_critical_pct=88.0,
        vram_reload_pct=75.0,
        speech_buffer_ms=500,
        description="Medium Poly-clinic (up to 5 active OPD rooms) — Adaptive VRAM",
    ),
    "hospital_large": DeploymentProfile(
        name="hospital_large",
        max_concurrent_sessions=20,
        pipeline_queue_size=40,
        whisper_beam_size=3,
        whisper_num_workers=8,
        llm_vram_offload_layers=16,
        vram_critical_pct=85.0,
        vram_reload_pct=70.0,
        speech_buffer_ms=600,
        description="Large Enterprise Hospital — High concurrency, priority GPU scheduling",
    ),
}


def get_deployment_profile(mode_name: str) -> DeploymentProfile:
    """Get preset profile by name, defaulting to hospital_medium."""
    mode_key = mode_name.lower().strip()
    if mode_key not in PROFILES:
        logger.warning(f"Unknown deployment mode '{mode_name}' — falling back to hospital_medium")
        return PROFILES["hospital_medium"]
    return PROFILES[mode_key]


def apply_deployment_profile(cfg: any, profile: DeploymentProfile) -> None:
    """Apply deployment profile settings to a SpeechConfig instance."""
    cfg.PIPELINE_QUEUE_SIZE = profile.pipeline_queue_size
    cfg.WHISPER_BEAM_SIZE = profile.whisper_beam_size
    cfg.WHISPER_NUM_WORKERS = profile.whisper_num_workers
    cfg.LLM_N_GPU_LAYERS = profile.llm_vram_offload_layers
    cfg.VRAM_CRITICAL_PCT = profile.vram_critical_pct
    cfg.VRAM_RELOAD_PCT = profile.vram_reload_pct
    cfg.WHISPER_CHUNK_MS = profile.speech_buffer_ms
    logger.info(f"Applied deployment profile: {profile.name} — {profile.description}")
