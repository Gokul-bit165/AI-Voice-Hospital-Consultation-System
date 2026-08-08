"""
ws_audio.py — WebSocket endpoint for real-time audio streaming.

Endpoint: WS /api/v1/speech/ws/audio

Query params:
  doctor_id   (optional) doctor UUID for speaker verification
  session_id  (optional) client-provided session UUID
  token       JWT Bearer token (required for auth)
  activate    "true" to bypass wake word and start immediately

Wire format (receive):
  Binary frames: raw PCM, 16kHz, 16-bit LE, mono

Wire format (send):
  JSON text frames:
  {"type": "partial", "text": "...", "confidence": 0.92, ...}
  {"type": "final",   "text": "...", "medicines": [...], ...}
  {"type": "error",   "code": "...", "message": "..."}
  {"type": "metrics", ...}
  {"type": "quality_warn", "warnings": [...]}
  {"type": "connected", "session_id": "...", "doctor_registered": true}
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from jose import jwt, JWTError

from backend.speech.config import speech_cfg
from backend.speech.stream.audio_pipeline import AudioPipeline
from backend.speech.speaker.ecapa_speaker import ECAPASpeakerVerifier
from backend.speech.monitoring.metrics import MetricsCollector

logger = logging.getLogger(__name__)

speech_router = APIRouter()


# ── JWT helper ────────────────────────────────────────────────────────────────

def _decode_jwt(token: str) -> Optional[dict]:
    """Decode JWT using the same secret as the main backend."""
    try:
        payload = jwt.decode(
            token,
            speech_cfg.JWT_SECRET_KEY,
            algorithms=[speech_cfg.JWT_ALGORITHM],
        )
        if payload.get("type") != "access":
            return None
        return payload
    except JWTError:
        return None


# ── WebSocket handler ─────────────────────────────────────────────────────────

@speech_router.websocket("/ws/audio")
async def websocket_audio(
    websocket: WebSocket,
    token: str = Query(..., description="JWT access token"),
    doctor_id: Optional[str] = Query(None),
    session_id: Optional[str] = Query(None),
    activate: bool = Query(False, description="Bypass wake word — start immediately"),
):
    """
    Real-time audio streaming endpoint.

    Flow:
      1. Authenticate JWT
      2. Create AudioPipeline for this session
      3. Receive binary PCM frames → pipeline → send JSON back
      4. Emit metrics every 5 seconds
      5. Graceful disconnect cleanup
    """
    # ── Auth ─────────────────────────────────────────────────────────────────
    payload = _decode_jwt(token)
    if not payload:
        await websocket.close(code=4001, reason="Invalid or expired token")
        return

    # Use doctor_id from token if not provided in query
    effective_doctor_id = doctor_id or payload.get("sub")
    sid = session_id or str(uuid.uuid4())

    await websocket.accept()
    metrics = MetricsCollector.get_instance()
    metrics.session_connected(sid)

    # ── Pipeline init ─────────────────────────────────────────────────────────
    pipeline = AudioPipeline(session_id=sid, doctor_id=effective_doctor_id)

    # Check speaker registration status
    speaker = ECAPASpeakerVerifier(
        db_path=speech_cfg.SPEECH_DB_PATH,
    )
    doctor_registered = (
        speaker.is_registered(effective_doctor_id)
        if effective_doctor_id else False
    )

    # Auto-activate if requested or no wake word configured
    if activate or not speech_cfg.WAKE_WORD_ENABLED:
        pipeline.activate()

    # Send connected confirmation
    await websocket.send_json({
        "type": "connected",
        "session_id": sid,
        "doctor_id": effective_doctor_id,
        "doctor_registered": doctor_registered,
        "asr_engine": speech_cfg.ASR_ENGINE,
        "speaker_verify_enabled": speech_cfg.SPEAKER_VERIFY_ENABLED,
        "wake_word_enabled": speech_cfg.WAKE_WORD_ENABLED,
        "listening_active": not speech_cfg.WAKE_WORD_ENABLED or activate,
    })

    logger.info(
        f"WS connected: session={sid}, doctor={effective_doctor_id}, "
        f"registered={doctor_registered}"
    )

    # ── Background: read pipeline output and send to WebSocket ───────────────
    async def _sender():
        """Consume pipeline output queue and send to WebSocket."""
        async for output in pipeline.output_stream():
            try:
                await websocket.send_json(output.to_dict())
            except Exception as e:
                logger.warning(f"WS send error: {e}")
                break

    # ── Background: emit metrics every 5 seconds ──────────────────────────────
    async def _metrics_emitter():
        while True:
            await asyncio.sleep(5)
            try:
                snap = metrics.snapshot()
                snap["type"] = "metrics"
                snap["session_id"] = sid
                snap["session_stats"] = pipeline.session_stats
                await websocket.send_json(snap)
            except Exception:
                break

    sender_task  = asyncio.create_task(_sender())
    metrics_task = asyncio.create_task(_metrics_emitter())

    # ── Main receive loop ─────────────────────────────────────────────────────
    try:
        while True:
            # Receive binary PCM frame or control text message
            message = await websocket.receive()

            if message["type"] == "websocket.disconnect":
                break

            elif message.get("bytes"):
                pcm_bytes = message["bytes"]
                if not pcm_bytes:
                    continue
                # Non-blocking: pipeline runs in background tasks
                await pipeline.process_chunk(pcm_bytes)

            elif message.get("text"):
                # Handle control messages from client (Priority 1 UI-driven controls)
                try:
                    ctrl = json.loads(message["text"])
                    cmd = ctrl.get("command")

                    if cmd in ("activate", "start_consultation", "start"):
                        pipeline.activate()
                        patient_id = ctrl.get("patient_id")
                        if patient_id:
                            pipeline._state.patient_id = patient_id
                        await websocket.send_json({"type": "ack", "command": cmd, "status": "listening"})

                    elif cmd in ("deactivate", "generate_prescription", "stop_consultation", "stop"):
                        pipeline.deactivate()
                        await websocket.send_json({"type": "ack", "command": cmd, "status": "stopped"})

                    elif cmd == "set_patient_id":
                        pid = ctrl.get("patient_id")
                        pipeline._state.patient_id = pid
                        await websocket.send_json({"type": "ack", "command": "set_patient_id", "patient_id": pid})

                    elif cmd == "status":
                        await websocket.send_json({
                            "type": "status",
                            **pipeline.session_stats,
                        })
                    elif cmd == "ping":
                        await websocket.send_json({"type": "pong"})
                except json.JSONDecodeError:
                    pass

    except WebSocketDisconnect:
        logger.info(f"WS disconnected: session={sid}")
    except Exception as e:
        logger.error(f"WS error: {e}", exc_info=True)
        try:
            await websocket.send_json({
                "type": "error",
                "code": "internal_error",
                "message": str(e),
            })
        except Exception:
            pass
    finally:
        sender_task.cancel()
        metrics_task.cancel()
        await pipeline.close()
        metrics.session_disconnected(sid)
        logger.info(f"WS cleanup complete: session={sid}")
