"""
conftest.py — Shared pytest fixtures for speech module tests.
"""
import pytest
import json
import os
import numpy as np


@pytest.fixture(scope="session")
def sample_sr():
    return 16000


@pytest.fixture
def silence_audio(sample_sr):
    """1 second of silence."""
    return np.zeros(sample_sr, dtype=np.float32)


@pytest.fixture
def speech_audio(sample_sr):
    """Synthetic speech-like audio (harmonic signal at 150 Hz)."""
    duration = 2.0
    t = np.linspace(0, duration, int(sample_sr * duration))
    signal = sum(np.sin(2 * np.pi * 150 * k * t) / k for k in range(1, 6))
    signal = signal.astype(np.float32)
    signal /= np.max(np.abs(signal) + 1e-9)
    return (signal * 0.3).astype(np.float32)


@pytest.fixture
def speech_pcm_bytes(speech_audio):
    """Raw 16-bit PCM bytes from speech_audio."""
    return (speech_audio * 32768).astype(np.int16).tobytes()


@pytest.fixture
def small_medicine_db(tmp_path):
    """A minimal medicines.json with 15 common drugs."""
    medicines = [
        "Metformin 500mg", "Metformin 1000mg",
        "Amoxicillin 250mg", "Amoxicillin 500mg",
        "Paracetamol", "Paracetamol 500mg",
        "Azithromycin 500mg", "Atorvastatin 20mg",
        "Amlodipine 5mg", "Metoprolol 25mg",
        "Pantoprazole 40mg", "Ciprofloxacin 500mg",
        "Cetirizine 10mg", "Losartan 50mg", "Aspirin 75mg",
    ]
    path = tmp_path / "medicines.json"
    path.write_text(json.dumps(medicines))
    return str(path)


@pytest.fixture
def speech_db(tmp_path):
    """Initialize a fresh speech.db for each test."""
    from backend.speech.models.speech_db import init_db
    db_path = str(tmp_path / "speech.db")
    init_db(db_path)
    return db_path


@pytest.fixture
def random_embedding():
    """192-dimensional L2-normalized embedding."""
    rng = np.random.default_rng(42)
    emb = rng.standard_normal(192).astype(np.float32)
    emb /= np.linalg.norm(emb)
    return emb
