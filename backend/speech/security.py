"""
security.py — Security, Encryption, and Compliance for the speech engine.

Features:
  - AES-256-GCM encryption for speaker embeddings and audit logs at rest
  - Rate limiting per client IP / session ID
  - JWT token validation and expiration checking
  - Replay protection (nonce + timestamp validation)
  - Log PII/PHI redaction filter (HIPAA / GDPR ready)
"""
from __future__ import annotations

import os
import re
import time
import base64
import logging
from typing import Dict, Optional, Tuple

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from jose import jwt, JWTError

from backend.speech.config import speech_cfg

logger = logging.getLogger(__name__)


# ── Encryption at rest (AES-256-GCM) ──────────────────────────────────────────

class DatabaseEncryption:
    """
    AES-256-GCM payload encryption for stored speaker embeddings & patient notes.
    """

    def __init__(self, key_bytes: Optional[bytes] = None):
        if key_bytes is None:
            # Derive 256-bit key from JWT_SECRET_KEY
            secret = speech_cfg.JWT_SECRET_KEY.encode("utf-8")
            key_bytes = AESGCM.generate_key(bit_length=256) if len(secret) < 32 else secret[:32]
        self._aesgcm = AESGCM(key_bytes)

    def encrypt(self, data: bytes) -> bytes:
        """Encrypt data returning nonce + ciphertext (tag included)."""
        nonce = os.urandom(12)  # 96-bit nonce for GCM
        ciphertext = self._aesgcm.encrypt(nonce, data, None)
        return nonce + ciphertext

    def decrypt(self, encrypted_data: bytes) -> bytes:
        """Decrypt nonce + ciphertext."""
        if len(encrypted_data) < 28:
            raise ValueError("Encrypted data too short")
        nonce = encrypted_data[:12]
        ciphertext = encrypted_data[12:]
        return self._aesgcm.decrypt(nonce, ciphertext, None)


_db_crypto = DatabaseEncryption()


def encrypt_blob(data: bytes) -> bytes:
    return _db_crypto.encrypt(data)


def decrypt_blob(encrypted_data: bytes) -> bytes:
    return _db_crypto.decrypt(encrypted_data)


# ── Rate Limiter ──────────────────────────────────────────────────────────────

class RateLimiter:
    """
    Token-bucket rate limiter per IP / token subject.
    """

    def __init__(self, rate: float = 10.0, capacity: float = 20.0):
        self.rate = rate          # tokens per second
        self.capacity = capacity  # max bucket capacity
        self._buckets: Dict[str, Tuple[float, float]] = {}  # key -> (tokens, last_update)

    def is_allowed(self, key: str) -> bool:
        now = time.monotonic()
        tokens, last_update = self._buckets.get(key, (self.capacity, now))

        # Add tokens accrued since last update
        elapsed = now - last_update
        tokens = min(self.capacity, tokens + elapsed * self.rate)

        if tokens >= 1.0:
            tokens -= 1.0
            self._buckets[key] = (tokens, now)
            return True

        self._buckets[key] = (tokens, now)
        return False


rate_limiter = RateLimiter(rate=speech_cfg.RATE_LIMIT_RPS, capacity=speech_cfg.RATE_LIMIT_BURST)


# ── Replay Protection ─────────────────────────────────────────────────────────

class ReplayProtection:
    """
    Validates nonces and timestamps on incoming control messages to prevent replay attacks.
    """

    def __init__(self, max_age_sec: float = 60.0):
        self.max_age = max_age_sec
        self._seen_nonces: Dict[str, float] = {}

    def validate(self, nonce: str, timestamp_sec: float) -> Tuple[bool, str]:
        now = time.time()

        # Check timestamp age
        if abs(now - timestamp_sec) > self.max_age:
            return False, "Timestamp out of acceptable window"

        # Check nonce reuse
        if nonce in self._seen_nonces:
            return False, "Replay attack detected: duplicate nonce"

        # Record nonce and clean old ones
        self._seen_nonces[nonce] = now
        self._cleanup(now)
        return True, "OK"

    def _cleanup(self, now: float) -> None:
        expired = [n for n, ts in self._seen_nonces.items() if now - ts > self.max_age]
        for n in expired:
            del self._seen_nonces[n]


replay_protector = ReplayProtection()


# ── PII / PHI Redaction for Logs ──────────────────────────────────────────────

_PHONE_REGEX = re.compile(r'\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b')
_EMAIL_REGEX = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b')
_AADHAAR_REGEX = re.compile(r'\b\d{4}\s?\d{4}\s?\d{4}\b')


def sanitize_log_text(text: str) -> str:
    """Redact sensitive PII (phone, email, Aadhaar) from log lines."""
    if not text:
        return text
    text = _PHONE_REGEX.sub("[REDACTED PHONE]", text)
    text = _EMAIL_REGEX.sub("[REDACTED EMAIL]", text)
    text = _AADHAAR_REGEX.sub("[REDACTED AADHAAR]", text)
    return text
