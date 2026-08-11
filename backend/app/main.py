from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.app.core.config import settings
from backend.app.core.api_keys import load_api_keys

# ── Product routers ──────────────────────────────────────────────────────────────
from backend.app.api.v1.endpoints import auth, patients, visits, prescriptions, voice_command, admin, records, rag, register

# ── GPU Speech Engine — disabled for MVP (Phase 2) ───────────────────────────
# Uncomment to enable: requires NVIDIA GPU + nvidia-container-toolkit
# try:
#     from backend.speech.api.ws_audio import speech_router
#     from backend.speech.api.speaker_routes import speaker_router
#     from backend.speech.api.metrics_routes import metrics_router
#     _SPEECH_ENABLED = True
# except ImportError:
#     _SPEECH_ENABLED = False
_SPEECH_ENABLED = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("MetroVoice AI starting...")
    await load_api_keys()
    print("API keys loaded. Ready.")
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="MetroVoice AI — Voice-to-Prescription for Doctors.",
    version="2.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Core product routes ───────────────────────────────────────────────────────
app.include_router(auth.router,          prefix=f"{settings.API_V1_STR}/auth",          tags=["auth"])
app.include_router(patients.router,      prefix=f"{settings.API_V1_STR}/patients",      tags=["patients"])
app.include_router(visits.router,        prefix=f"{settings.API_V1_STR}",               tags=["visits"])
app.include_router(prescriptions.router, prefix=f"{settings.API_V1_STR}",               tags=["prescriptions"])
app.include_router(voice_command.router, prefix=f"{settings.API_V1_STR}/voice",         tags=["voice"])
app.include_router(admin.router,         prefix=f"{settings.API_V1_STR}/admin",         tags=["admin"])
app.include_router(rag.router,           prefix=f"{settings.API_V1_STR}",               tags=["rag"])
app.include_router(records.router,       prefix=f"{settings.API_V1_STR}",               tags=["records"])
app.include_router(register.router,      prefix=f"{settings.API_V1_STR}",               tags=["register"])


@app.get("/")
def read_root():
    return {
        "status": "online",
        "service": settings.PROJECT_NAME,
        "version": "2.0.0",
        "docs_url": "/docs",
        "mode": "voice-to-prescription"
    }


@app.get("/health")
def health_check():
    return {"status": "healthy"}
