"""
correction_routes.py — REST API endpoints for Self-Learning Corrections (Priority 5).

Endpoints:
  POST /api/v1/speech/corrections/learn — Submit a doctor's manual correction
  GET  /api/v1/speech/corrections/{doctor_id} — List learned corrections for a doctor
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from jose import jwt, JWTError
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from backend.speech.config import speech_cfg
from backend.speech.postprocess.self_learning import SelfLearningCorrectionEngine
from backend.speech.models.speech_db import get_doctor_corrections

logger = logging.getLogger(__name__)

correction_router = APIRouter()
_security = HTTPBearer()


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
        return payload
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")


class LearnCorrectionRequest(BaseModel):
    wrong_text: str = Field(..., min_length=2, description="Original wrong text from ASR")
    corrected_text: str = Field(..., min_length=2, description="Corrected text submitted by doctor")
    doctor_id: Optional[str] = Field(None, description="Doctor UUID (defaults to JWT subject)")


class LearnCorrectionResponse(BaseModel):
    success: bool
    doctor_id: str
    wrong_text: str
    corrected_text: str
    message: str


@correction_router.post(
    "/corrections/learn",
    response_model=LearnCorrectionResponse,
    summary="Record a manual doctor correction for self-learning",
)
async def learn_correction(
    req: LearnCorrectionRequest,
    current_user: dict = Depends(_get_current_user),
):
    doctor_id = req.doctor_id or current_user.get("sub")
    if not doctor_id:
        raise HTTPException(status_code=400, detail="doctor_id required")

    engine = SelfLearningCorrectionEngine(speech_cfg.SPEECH_DB_PATH, doctor_id=doctor_id)
    success = engine.learn(req.wrong_text, req.corrected_text)

    if not success:
        raise HTTPException(status_code=400, detail="Failed to record correction")

    return LearnCorrectionResponse(
        success=True,
        doctor_id=doctor_id,
        wrong_text=req.wrong_text,
        corrected_text=req.corrected_text,
        message="Manual correction learned successfully",
    )


@correction_router.get(
    "/corrections/{doctor_id}",
    summary="Get all learned corrections for a doctor",
)
async def get_corrections(
    doctor_id: str,
    current_user: dict = Depends(_get_current_user),
):
    corrections = get_doctor_corrections(speech_cfg.SPEECH_DB_PATH, doctor_id)
    return {
        "doctor_id": doctor_id,
        "corrections": corrections,
        "count": len(corrections),
    }
