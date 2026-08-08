"""
speaker_routes.py — Speaker enrollment and verification REST API.

Endpoints:
  POST /api/v1/speech/voice/register          — enroll doctor voice (20s audio)
  POST /api/v1/speech/voice/verify            — one-shot verify clip
  GET  /api/v1/speech/voice/status/{doctor_id} — check registration status
  DELETE /api/v1/speech/voice/register/{doctor_id} — remove profile
  PATCH /api/v1/speech/voice/threshold/{doctor_id} — update per-doctor threshold
"""
from __future__ import annotations

import base64
import logging
from typing import Optional

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from jose import jwt, JWTError
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from backend.speech.config import speech_cfg
from backend.speech.speaker.ecapa_speaker import ECAPASpeakerVerifier
from backend.speech.models.speech_db import list_registered_doctors

logger = logging.getLogger(__name__)

speaker_router = APIRouter()
_security = HTTPBearer()


# ── Auth helper ───────────────────────────────────────────────────────────────

def _get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_security)
) -> dict:
    token = credentials.credentials
    try:
        payload = jwt.decode(
            token,
            speech_cfg.JWT_SECRET_KEY,
            algorithms=[speech_cfg.JWT_ALGORITHM],
        )
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        return payload
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


def _require_admin(payload: dict = Depends(_get_current_user)) -> dict:
    if payload.get("role") not in ("Admin", "admin"):
        raise HTTPException(status_code=403, detail="Admin role required")
    return payload


# ── Schemas ───────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    audio_base64: str = Field(..., description="Base64-encoded WAV/PCM audio (≥20 seconds)")
    doctor_id: Optional[str] = Field(None, description="Doctor UUID (defaults to token sub)")
    threshold: Optional[float] = Field(None, ge=0.0, le=1.0, description="Similarity threshold")

class RegisterResponse(BaseModel):
    success: bool
    message: str
    doctor_id: str
    threshold: float

class VerifyRequest(BaseModel):
    audio_base64: str = Field(..., description="Base64-encoded WAV/PCM audio clip")
    doctor_id: Optional[str] = Field(None)

class VerifyResponse(BaseModel):
    verified: bool
    similarity: float
    threshold: float
    doctor_id: str
    method: str

class StatusResponse(BaseModel):
    doctor_id: str
    is_registered: bool
    threshold: Optional[float] = None

class ThresholdUpdateRequest(BaseModel):
    threshold: float = Field(..., ge=0.0, le=1.0)

class ThresholdUpdateResponse(BaseModel):
    success: bool
    doctor_id: str
    threshold: float


# ── Helper: decode audio bytes ────────────────────────────────────────────────

def _decode_audio(audio_base64: str) -> tuple[np.ndarray, int]:
    """Decode base64 audio → float32 numpy array + sample rate."""
    try:
        raw_bytes = base64.b64decode(audio_base64)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 audio data")

    # Try WAV parsing first
    try:
        import io
        import wave
        with wave.open(io.BytesIO(raw_bytes)) as wf:
            sr = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
            audio_np = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
            return audio_np, sr
    except Exception:
        pass

    # Fallback: assume raw 16-bit PCM at 16kHz
    try:
        audio_np = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        return audio_np, 16000
    except Exception:
        raise HTTPException(status_code=400, detail="Could not decode audio data")


def _get_verifier() -> ECAPASpeakerVerifier:
    return ECAPASpeakerVerifier(
        model_dir=speech_cfg.SPEAKER_MODEL_DIR,
        device=speech_cfg.SPEAKER_DEVICE,
        db_path=speech_cfg.SPEECH_DB_PATH,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────

@speaker_router.post(
    "/voice/register",
    response_model=RegisterResponse,
    summary="Register doctor voice profile",
    description=(
        "Submit ≥20 seconds of doctor speech audio. "
        "Computes ECAPA-TDNN embedding and stores it for future verification."
    ),
)
async def register_voice(
    req: RegisterRequest,
    current_user: dict = Depends(_get_current_user),
):
    doctor_id = req.doctor_id or current_user.get("sub")
    if not doctor_id:
        raise HTTPException(status_code=400, detail="doctor_id required")

    # Only allow doctors to register their own profile (or admin any profile)
    if req.doctor_id and req.doctor_id != current_user.get("sub"):
        if current_user.get("role") not in ("Admin", "admin"):
            raise HTTPException(
                status_code=403,
                detail="Cannot register a different doctor's profile"
            )

    audio_np, sr = _decode_audio(req.audio_base64)
    duration = len(audio_np) / sr

    if duration < speech_cfg.SPEAKER_ENROLL_SEC * 0.7:  # allow 30% shorter
        raise HTTPException(
            status_code=422,
            detail=f"Audio too short ({duration:.1f}s). "
                   f"Need at least {speech_cfg.SPEAKER_ENROLL_SEC * 0.7:.0f}s."
        )

    verifier = _get_verifier()
    threshold = req.threshold or speech_cfg.SPEAKER_DEFAULT_THRESHOLD

    success, message = await verifier.register_async(audio_np, doctor_id, sr, threshold)
    # Note: register_async signature is (doctor_id, audio, sr, threshold)
    success, message = await verifier.register_async(doctor_id, audio_np, sr, threshold)

    if not success:
        raise HTTPException(status_code=500, detail=message)

    logger.info(f"Voice profile registered: doctor={doctor_id}, threshold={threshold}")
    return RegisterResponse(
        success=True,
        message=message,
        doctor_id=doctor_id,
        threshold=threshold,
    )


@speaker_router.post(
    "/voice/verify",
    response_model=VerifyResponse,
    summary="Verify audio against registered doctor profile",
)
async def verify_voice(
    req: VerifyRequest,
    current_user: dict = Depends(_get_current_user),
):
    doctor_id = req.doctor_id or current_user.get("sub")
    if not doctor_id:
        raise HTTPException(status_code=400, detail="doctor_id required")

    audio_np, sr = _decode_audio(req.audio_base64)
    verifier = _get_verifier()
    result = await verifier.verify_async(doctor_id, audio_np, sr)

    return VerifyResponse(
        verified=result.verified,
        similarity=round(result.similarity, 4),
        threshold=result.threshold,
        doctor_id=result.doctor_id,
        method=result.method,
    )


@speaker_router.get(
    "/voice/status/{doctor_id}",
    response_model=StatusResponse,
    summary="Check if a doctor has a registered voice profile",
)
async def get_voice_status(
    doctor_id: str,
    current_user: dict = Depends(_get_current_user),
):
    verifier = _get_verifier()
    is_registered = verifier.is_registered(doctor_id)

    threshold = None
    if is_registered:
        from backend.speech.models.speech_db import load_embedding
        stored = load_embedding(speech_cfg.SPEECH_DB_PATH, doctor_id)
        if stored:
            _, threshold = stored

    return StatusResponse(
        doctor_id=doctor_id,
        is_registered=is_registered,
        threshold=threshold,
    )


@speaker_router.delete(
    "/voice/register/{doctor_id}",
    summary="Delete a doctor's voice profile (Admin only)",
)
async def delete_voice_profile(
    doctor_id: str,
    current_user: dict = Depends(_require_admin),
):
    verifier = _get_verifier()
    deleted = verifier.delete_profile(doctor_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="No voice profile found for this doctor")
    return {"success": True, "doctor_id": doctor_id, "message": "Voice profile deleted"}


@speaker_router.patch(
    "/voice/threshold/{doctor_id}",
    response_model=ThresholdUpdateResponse,
    summary="Update per-doctor similarity threshold",
)
async def update_threshold(
    doctor_id: str,
    req: ThresholdUpdateRequest,
    current_user: dict = Depends(_get_current_user),
):
    # Doctors can only update their own threshold; admins can update anyone's
    if doctor_id != current_user.get("sub") and current_user.get("role") not in ("Admin", "admin"):
        raise HTTPException(status_code=403, detail="Cannot modify another doctor's threshold")

    verifier = _get_verifier()
    success = verifier.set_threshold(doctor_id, req.threshold)
    if not success:
        raise HTTPException(status_code=404, detail="No voice profile found")

    return ThresholdUpdateResponse(
        success=True,
        doctor_id=doctor_id,
        threshold=req.threshold,
    )


@speaker_router.get(
    "/voice/registered",
    summary="List all registered doctors (Admin only)",
)
async def list_registered(
    current_user: dict = Depends(_require_admin),
):
    doctors = list_registered_doctors(speech_cfg.SPEECH_DB_PATH)
    return {"registered_doctors": doctors, "count": len(doctors)}
