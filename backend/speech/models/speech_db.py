"""
SQLite storage for local speech engine:
- Speaker embeddings (ECAPA-TDNN profiles)
- Dynamic doctor vocabulary (custom medical dictation terms)
- Self-learning corrections (doctor postprocessing corrections)
"""
from __future__ import annotations

import os
import sqlite3
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Union
import numpy as np

from backend.speech.config import speech_cfg

logger = logging.getLogger(__name__)


def _get_db_path(db_path: Optional[str] = None) -> str:
    path = db_path or speech_cfg.SPEECH_DB_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return path


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize SQLite database tables for speech service."""
    target_path = _get_db_path(db_path)
    logger.info(f"Initializing SQLite speech DB at {target_path}")

    with sqlite3.connect(target_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS speaker_embeddings (
                doctor_id TEXT PRIMARY KEY,
                embedding BLOB NOT NULL,
                threshold REAL NOT NULL,
                num_samples INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS speaker_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doctor_id TEXT NOT NULL,
                label TEXT DEFAULT 'default',
                embedding BLOB NOT NULL,
                threshold REAL NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS doctor_vocab (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doctor_id TEXT NOT NULL,
                term TEXT NOT NULL,
                category TEXT DEFAULT 'drug',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS doctor_corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doctor_id TEXT NOT NULL,
                original TEXT NOT NULL,
                corrected TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()


def _to_bytes(embedding: Union[bytes, np.ndarray]) -> bytes:
    if isinstance(embedding, np.ndarray):
        return embedding.astype(np.float32).tobytes()
    return embedding


def save_embedding(
    db_path: Optional[str],
    doctor_id: str,
    embedding: Union[bytes, np.ndarray],
    threshold: float = 0.75,
    num_samples: int = 1
) -> None:
    path = _get_db_path(db_path)
    emb_bytes = _to_bytes(embedding)

    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO speaker_embeddings (doctor_id, embedding, threshold, num_samples, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(doctor_id) DO UPDATE SET
                embedding = excluded.embedding,
                threshold = excluded.threshold,
                num_samples = speaker_embeddings.num_samples + 1,
                updated_at = CURRENT_TIMESTAMP
        """, (doctor_id, emb_bytes, threshold, num_samples))
        conn.commit()


def load_embedding(db_path: Optional[str], doctor_id: str) -> Optional[Tuple[bytes, float]]:
    path = _get_db_path(db_path)
    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT embedding, threshold FROM speaker_embeddings WHERE doctor_id = ?
        """, (doctor_id,))
        row = cursor.fetchone()
        if row:
            return row[0], row[1]
    return None


def save_profile_embedding(
    db_path: Optional[str],
    doctor_id: str,
    embedding: Union[bytes, np.ndarray],
    label: str = "default",
    threshold: float = 0.75,
    max_profiles: int = 5
) -> None:
    path = _get_db_path(db_path)
    emb_bytes = _to_bytes(embedding)

    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO speaker_profiles (doctor_id, label, embedding, threshold)
            VALUES (?, ?, ?, ?)
        """, (doctor_id, label, emb_bytes, threshold))

        # Enforce max profiles
        cursor.execute("""
            SELECT id FROM speaker_profiles WHERE doctor_id = ? ORDER BY id DESC
        """, (doctor_id,))
        rows = cursor.fetchall()
        if len(rows) > max_profiles:
            to_delete = [r[0] for r in rows[max_profiles:]]
            cursor.executemany("DELETE FROM speaker_profiles WHERE id = ?", [(i,) for i in to_delete])

        conn.commit()

    # Sync single summary embedding table
    save_embedding(db_path, doctor_id, emb_bytes, threshold)


def load_profile_embeddings(db_path: Optional[str], doctor_id: str) -> List[Tuple[str, float, bytes]]:
    path = _get_db_path(db_path)
    results = []
    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT label, threshold, embedding FROM speaker_profiles WHERE doctor_id = ? ORDER BY id DESC
        """, (doctor_id,))
        rows = cursor.fetchall()
        for r in rows:
            results.append((r[0], r[1], r[2]))

    if not results:
        stored = load_embedding(db_path, doctor_id)
        if stored:
            results.append(("default", stored[1], stored[0]))

    return results


def delete_embedding(db_path: Optional[str], doctor_id: str) -> bool:
    path = _get_db_path(db_path)
    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM speaker_embeddings WHERE doctor_id = ?", (doctor_id,))
        cursor.execute("DELETE FROM speaker_profiles WHERE doctor_id = ?", (doctor_id,))
        conn.commit()
    return True


def list_registered_doctors(db_path: Optional[str] = None) -> List[str]:
    path = _get_db_path(db_path)
    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT doctor_id FROM speaker_embeddings")
        rows = cursor.fetchall()
        return [r[0] for r in rows]


def add_vocab_term(db_path: Optional[str], doctor_id: str, term: str, category: str = "drug") -> None:
    path = _get_db_path(db_path)
    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO doctor_vocab (doctor_id, term, category)
            VALUES (?, ?, ?)
        """, (doctor_id, term.strip(), category))
        conn.commit()


def get_vocab_terms(db_path: Optional[str], doctor_id: str) -> List[str]:
    path = _get_db_path(db_path)
    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT DISTINCT term FROM doctor_vocab WHERE doctor_id = ?
        """, (doctor_id,))
        rows = cursor.fetchall()
        return [r[0] for r in rows]


def prune_old_vocab(db_path: Optional[str] = None, days: int = 30) -> None:
    path = _get_db_path(db_path)
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM doctor_vocab WHERE created_at < ?", (cutoff,))
        conn.commit()


def add_doctor_correction(db_path: Optional[str], doctor_id: str, original: str, corrected: str) -> None:
    path = _get_db_path(db_path)
    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO doctor_corrections (doctor_id, original, corrected)
            VALUES (?, ?, ?)
        """, (doctor_id, original.strip(), corrected.strip()))
        conn.commit()


def get_doctor_corrections(db_path: Optional[str], doctor_id: str) -> Dict[str, str]:
    path = _get_db_path(db_path)
    with sqlite3.connect(path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT original, corrected FROM doctor_corrections WHERE doctor_id = ?
        """, (doctor_id,))
        rows = cursor.fetchall()
        return {r[0]: r[1] for r in rows}
