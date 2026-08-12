"""
speech_main.py — Standalone FastAPI app for the speech microservice.

Runs independently on port 8001 (separate from main backend on 8000).
Has its own Docker container with GPU passthrough.

Routes:
  WS  /api/v1/speech/ws/audio                 — streaming audio
  POST /api/v1/speech/voice/register           — speaker enrollment
  POST /api/v1/speech/voice/verify             — speaker verification
  GET  /api/v1/speech/voice/status/{doctor_id} — registration check
  DELETE /api/v1/speech/voice/register/{id}    — delete profile
  PATCH /api/v1/speech/voice/threshold/{id}    — update threshold
  GET  /api/v1/speech/metrics                  — metrics snapshot
  GET  /api/v1/speech/health                   — health check
  GET  /api/v1/speech/health/detailed          — component health
"""
from __future__ import annotations
import io
import wave
import logging
from contextlib import asynccontextmanager
import numpy as np

from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware

from backend.speech.config import speech_cfg
from backend.speech.engine import SpeechEngine
from backend.speech.api.ws_audio import speech_router
from backend.speech.api.speaker_routes import speaker_router
from backend.speech.api.metrics_routes import metrics_router
from backend.speech.api.correction_routes import correction_router
from backend.speech.deployment_profiles import get_deployment_profile, apply_deployment_profile

# Apply hospital deployment profile
_profile = get_deployment_profile(speech_cfg.HOSPITAL_DEPLOYMENT_MODE)
apply_deployment_profile(speech_cfg, _profile)

logging.basicConfig(
    level=getattr(logging, speech_cfg.SPEECH_LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: preload all models. Shutdown: release GPU resources."""
    engine = SpeechEngine.get()
    await engine.startup()
    yield
    await engine.shutdown()


# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Hospital Voice AI — Speech Engine",
    description=(
        "Local GPU-accelerated speech pipeline: "
        "VAD → DeepFilterNet → ECAPA Speaker Verify → Faster-Whisper → Medical Correction"
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=speech_cfg.SPEECH_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1/speech"

# WebSocket audio stream
app.include_router(speech_router, prefix=API_PREFIX, tags=["streaming"])

# Speaker enrollment / verification REST
app.include_router(speaker_router, prefix=API_PREFIX, tags=["speaker"])

# Monitoring
app.include_router(metrics_router, prefix=API_PREFIX, tags=["monitoring"])

# Self-learning doctor corrections
app.include_router(correction_router, prefix=API_PREFIX, tags=["corrections"])


@app.post("/api/v1/speech/transcribe")
async def transcribe_audio_rest(
    file: UploadFile = File(...),
):
    """
    REST endpoint for single-file local Whisper transcription on GPU/CPU.
    """
    audio_bytes = await file.read()
    if not audio_bytes:
        return {"transcript": "", "confidence": 0.0, "engine": "whisper"}

    audio_np = None
    try:
        import soundfile as sf
        audio_data, sr = sf.read(io.BytesIO(audio_bytes))
        if len(audio_data.shape) > 1:
            audio_data = audio_data.mean(axis=1)
        if sr != 16000:
            try:
                import librosa
                audio_data = librosa.resample(audio_data, orig_sr=sr, target_sr=16000)
            except Exception:
                pass
        audio_np = audio_data.astype(np.float32)
    except Exception as sf_err:
        logger.debug(f"soundfile decode notice: {sf_err}")

    if audio_np is None:
        try:
            with wave.open(io.BytesIO(audio_bytes), 'rb') as wf:
                n_channels = wf.getnchannels()
                sample_width = wf.getsampwidth()
                framerate = wf.getframerate()
                frames = wf.readframes(wf.getnframes())

                if sample_width == 2:
                    data = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
                elif sample_width == 4:
                    data = np.frombuffer(frames, dtype=np.float32)
                else:
                    data = np.frombuffer(frames, dtype=np.uint8).astype(np.float32) / 128.0 - 1.0

                if n_channels > 1:
                    data = data.reshape(-1, n_channels).mean(axis=1)

                if framerate != 16000 and framerate > 0:
                    new_len = int(len(data) * 16000 / framerate)
                    if new_len > 0:
                        data = np.interp(np.linspace(0, len(data), new_len, endpoint=False), np.arange(len(data)), data)
                audio_np = data.astype(np.float32)
        except Exception as wave_err:
            logger.debug(f"wave decode notice: {wave_err}")

    if audio_np is None:
        header_offset = 44 if audio_bytes[:4] == b'RIFF' else 0
        raw_bytes = audio_bytes[header_offset:]
        if len(raw_bytes) % 2 != 0:
            raw_bytes = raw_bytes[:-1]
        audio_np = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0

    engine = SpeechEngine.get()
    asr = getattr(engine, "asr", None)
    if asr and asr.is_ready:
        res = await asr.transcribe(audio_np)
    else:
        from backend.speech.asr.whisper_engine import WhisperEngine
        asr = WhisperEngine()
        res = await asr.transcribe(audio_np)

    return {"transcript": res.text, "confidence": res.confidence, "engine": res.engine}


@app.get("/")
def root():
    engine = SpeechEngine.get()
    return {
        "service": "Hospital Voice AI — Speech Engine",
        "version": "1.0.0",
        "status": "ready" if engine.is_ready else "starting",
        "startup_time_sec": round(engine.startup_time, 1),
        "asr_engine": speech_cfg.ASR_ENGINE,
        "docs": "/docs",
    }


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "backend.speech_main:app",
        host=speech_cfg.SPEECH_HOST,
        port=speech_cfg.SPEECH_PORT,
        log_level=speech_cfg.SPEECH_LOG_LEVEL,
        reload=False,               # never reload in production (model reloading is expensive)
        workers=1,                  # single worker — GPU resources are not fork-safe
        loop="uvloop",
        ws_ping_interval=30,
        ws_ping_timeout=60,
    )
