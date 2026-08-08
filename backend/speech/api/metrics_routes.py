"""
metrics_routes.py — REST endpoints for monitoring dashboard.

GET /api/v1/speech/metrics          — full metrics snapshot
GET /api/v1/speech/health           — health check
GET /api/v1/speech/health/detailed  — detailed component health
"""
from __future__ import annotations

from fastapi import APIRouter

from backend.speech.monitoring.metrics import MetricsCollector
from backend.speech.config import speech_cfg

metrics_router = APIRouter()


@metrics_router.get("/health")
async def health_check():
    return {"status": "ok", "service": "speech-engine", "version": "1.0.0"}


@metrics_router.get("/health/detailed")
async def detailed_health():
    """Check each pipeline component's readiness."""
    components = {}

    # Whisper
    try:
        from backend.speech.asr.whisper_engine import WhisperEngine
        w = WhisperEngine()
        components["whisper"] = {"status": "ready" if w.is_ready else "not_loaded", "model": w.model_name}
    except Exception as e:
        components["whisper"] = {"status": "error", "error": str(e)}

    # Speaker verifier
    try:
        from backend.speech.speaker.ecapa_speaker import ECAPASpeakerVerifier
        sv = ECAPASpeakerVerifier(db_path=speech_cfg.SPEECH_DB_PATH)
        registered = sv.list_registered()
        components["speaker_verifier"] = {"status": "ready", "registered_doctors": len(registered)}
    except Exception as e:
        components["speaker_verifier"] = {"status": "error", "error": str(e)}

    # Medicine validator
    try:
        from backend.speech.validation.medicine_validator import MedicineValidator
        mv = MedicineValidator()
        components["medicine_validator"] = {
            "status": "ready" if mv._loaded else "not_loaded",
            "term_count": len(mv._term_keys),
        }
    except Exception as e:
        components["medicine_validator"] = {"status": "error", "error": str(e)}

    # LLM corrector
    try:
        from backend.speech.postprocess.medical_corrector import create_correction_engine
        engine = create_correction_engine()
        components["medical_corrector"] = {"status": "ready", "engine": engine.engine_name}
    except Exception as e:
        components["medical_corrector"] = {"status": "error", "error": str(e)}

    # GPU
    metrics = MetricsCollector.get_instance()
    gpu = metrics._get_gpu_metrics()
    components["gpu"] = gpu

    all_ok = all(
        c.get("status") in ("ready", "ok")
        for c in components.values()
        if isinstance(c, dict) and "status" in c
    )

    return {
        "status": "ok" if all_ok else "degraded",
        "components": components,
        "asr_engine": speech_cfg.ASR_ENGINE,
        "speaker_verify_enabled": speech_cfg.SPEAKER_VERIFY_ENABLED,
        "noise_reduction_enabled": speech_cfg.NOISE_REDUCTION_ENABLED,
        "local_llm_enabled": speech_cfg.LOCAL_LLM_ENABLED,
        "wake_word_enabled": speech_cfg.WAKE_WORD_ENABLED,
    }


@metrics_router.get("/metrics")
async def get_metrics():
    """Full real-time metrics snapshot."""
    metrics = MetricsCollector.get_instance()
    return metrics.snapshot()


@metrics_router.get("/metrics/prometheus")
async def get_prometheus_metrics():
    """Prometheus-formatted plain text metrics for Grafana dashboards."""
    from fastapi.responses import PlainTextResponse
    from backend.speech.monitoring.prometheus_exporter import generate_prometheus_metrics
    return PlainTextResponse(generate_prometheus_metrics())


@metrics_router.get("/metrics/export.csv")
async def export_csv_metrics():
    """CSV export of performance metrics."""
    from fastapi.responses import Response
    from backend.speech.monitoring.prometheus_exporter import generate_csv_metrics
    csv_data = generate_csv_metrics()
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=speech_metrics.csv"}
    )
