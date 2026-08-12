import os
from typing import List, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    PROJECT_NAME: str = "MetroVoice AI"
    API_V1_STR: str = "/api/v1"

    # ── Security ──────────────────────────────────────────────────────────────
    JWT_SECRET_KEY: str = Field(default="supersecretjwtkeyforhospitalvoiceai1234567890!")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7   # 7 days (mobile-friendly)
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 30  # 30 days

    # ── Encryption ────────────────────────────────────────────────────────────
    # Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    ENCRYPTION_KEY: str = Field(default="8fKx_ZJvW9-B_T_zKz7X5d9G7O5l_G3vW2m_K1o_zX4=")

    # ── Database ──────────────────────────────────────────────────────────────
    DATABASE_URL: str = Field(default="postgresql+asyncpg://postgres:postgres@localhost:5435/hospital_voiceai")

    # ── LLM / AI Keys ─────────────────────────────────────────────────────────
    LLM_PROVIDER: str = Field(default="local")       # 'local', 'ollama', 'gemini', or 'openai'
    USE_LOCAL_LLM: bool = Field(default=True)
    LOCAL_LLM_URL: str = Field(default="http://127.0.0.1:11434/v1")  # Ollama / LM Studio OpenAI-compatible endpoint
    LOCAL_LLM_MODEL: str = Field(default="qwen2.5:3b")
    USE_LOCAL_WHISPER: bool = Field(default=True)
    LOCAL_SPEECH_URL: str = Field(default="http://127.0.0.1:8001")    # Local Speech Engine
    LOCAL_SPEECH_TIMEOUT: int = Field(default=45)                     # Timeout in seconds for STT transcription
    OPENAI_API_KEY: Optional[str] = Field(default=None)
    GEMINI_API_KEY: Optional[str] = Field(default=None)
    GROQ_API_KEY: Optional[str] = Field(default=None)  # Whisper STT (fallback)

    # ── Storage ───────────────────────────────────────────────────────────────
    # Use relative path so it works on any machine / Docker volume
    STORAGE_DIR: str = Field(default="./storage")
    CHROMA_DIR: str = Field(default="./storage/chroma")   # Phase 2

    # ── OCR (Phase 2) ─────────────────────────────────────────────────────────
    ENABLE_GEMINI_VISION_OCR: bool = Field(default=False)  # disabled for MVP

    # ── Self-serve Signup ─────────────────────────────────────────────────────
    ALLOW_SELF_REGISTRATION: bool = Field(default=True)

    # ── Twilio — WhatsApp / SMS delivery ──────────────────────────────────────
    TWILIO_ACCOUNT_SID: Optional[str] = Field(default=None)
    TWILIO_AUTH_TOKEN: Optional[str] = Field(default=None)
    TWILIO_WHATSAPP_NUMBER: str = Field(default="whatsapp:+14155238886")  # Twilio sandbox

    # ── Frontend public URL (for share links) ─────────────────────────────────
    APP_PUBLIC_URL: str = Field(default="http://localhost:3000")

    # ── CORS ──────────────────────────────────────────────────────────────────
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        # LAN access for mobile testing over Wi-Fi
        "http://192.168.1.1:3000",
        "http://10.0.0.1:3000",
    ]

    model_config = SettingsConfigDict(
        env_file=os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            ".env"
        ),
        case_sensitive=True,
        extra="ignore"
    )


settings = Settings()

# Ensure storage directories exist
os.makedirs(settings.STORAGE_DIR, exist_ok=True)
os.makedirs(os.path.join(settings.STORAGE_DIR, "patients"), exist_ok=True)
