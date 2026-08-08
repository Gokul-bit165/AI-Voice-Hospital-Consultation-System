"""
metrics.py — Real-time performance metrics collector.

Tracked metrics:
  - GPU utilization % (via pynvml)
  - GPU memory used/free
  - Audio RTF (Real-Time Factor)
  - P50/P95/P99 latency (partial and final)
  - Dropped chunks count
  - Active WebSocket sessions
  - ASR confidence histogram
  - Current noise level dB
  - Speaker similarity scores

Exposed via:
  - GET /api/v1/speech/metrics   → JSON snapshot
  - Prometheus-compatible /metrics endpoint (optional)
"""
from __future__ import annotations

import asyncio
import logging
import statistics
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class LatencyBucket:
    """Rolling window of latency measurements."""
    window_size: int = 200
    values: Deque[float] = field(default_factory=lambda: deque(maxlen=200))

    def add(self, ms: float) -> None:
        self.values.append(ms)

    def percentile(self, p: float) -> float:
        if not self.values:
            return 0.0
        sorted_vals = sorted(self.values)
        idx = int(len(sorted_vals) * p / 100)
        return sorted_vals[min(idx, len(sorted_vals) - 1)]

    @property
    def mean(self) -> float:
        return statistics.mean(self.values) if self.values else 0.0

    @property
    def p50(self) -> float:
        return self.percentile(50)

    @property
    def p95(self) -> float:
        return self.percentile(95)

    @property
    def p99(self) -> float:
        return self.percentile(99)


class MetricsCollector:
    """
    Thread-safe singleton metrics collector for the speech pipeline.
    """

    _instance: Optional["MetricsCollector"] = None
    _lock = threading.Lock()

    @classmethod
    def get_instance(cls) -> "MetricsCollector":
        with cls._lock:
            if cls._instance is None:
                cls._instance = MetricsCollector()
        return cls._instance

    def __init__(self):
        self._lock = threading.Lock()

        # Latency buckets
        self.partial_latency = LatencyBucket(200)
        self.final_latency   = LatencyBucket(200)

        # RTF tracking
        self._rtf_values: Deque[float] = deque(maxlen=100)

        # Confidence tracking
        self._confidence_values: Deque[float] = deque(maxlen=200)

        # Drop counters
        self._chunks_total: int = 0
        self._chunks_dropped: int = 0
        self._chunks_verified: int = 0

        # Active sessions
        self._active_sessions: Dict[str, float] = {}  # session_id → start_time

        # Noise levels (rolling)
        self._noise_levels: Deque[float] = deque(maxlen=50)

        # Speaker similarity (rolling)
        self._similarity_values: Deque[float] = deque(maxlen=50)

        # Service start time
        self._start_time = time.monotonic()

        # Priority 14: Stage-by-stage microsecond timing breakdowns
        self.stage_timings: Dict[str, LatencyBucket] = {
            "vad": LatencyBucket(200),
            "noise": LatencyBucket(200),
            "speaker": LatencyBucket(200),
            "asr": LatencyBucket(200),
            "corrector": LatencyBucket(200),
            "validator": LatencyBucket(200),
        }

    def record_stage_timing(self, stage: str, ms: float) -> None:
        with self._lock:
            if stage in self.stage_timings:
                self.stage_timings[stage].add(ms)

    # ── Recording methods ─────────────────────────────────────────────────────

    def record_latency(self, ms: float, is_final: bool = False) -> None:
        with self._lock:
            if is_final:
                self.final_latency.add(ms)
            else:
                self.partial_latency.add(ms)

    def record_rtf(self, rtf: float) -> None:
        with self._lock:
            self._rtf_values.append(rtf)

    def record_confidence(self, confidence: float) -> None:
        with self._lock:
            self._confidence_values.append(confidence)

    def record_chunk(self, dropped: bool = False, verified: bool = True) -> None:
        with self._lock:
            self._chunks_total += 1
            if dropped:
                self._chunks_dropped += 1
            if verified:
                self._chunks_verified += 1

    def record_noise(self, db: float) -> None:
        with self._lock:
            self._noise_levels.append(db)

    def record_similarity(self, similarity: float) -> None:
        with self._lock:
            self._similarity_values.append(similarity)

    def session_connected(self, session_id: str) -> None:
        with self._lock:
            self._active_sessions[session_id] = time.monotonic()

    def session_disconnected(self, session_id: str) -> None:
        with self._lock:
            self._active_sessions.pop(session_id, None)

    # ── GPU metrics ───────────────────────────────────────────────────────────

    def _get_gpu_metrics(self) -> dict:
        try:
            import pynvml
            pynvml.nvmlInit()
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            util = pynvml.nvmlDeviceGetUtilizationRates(handle)
            mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
            name = pynvml.nvmlDeviceGetName(handle)
            if isinstance(name, bytes):
                name = name.decode()

            return {
                "gpu_name": name,
                "gpu_util_pct": util.gpu,
                "memory_util_pct": util.memory,
                "memory_used_mb": round(mem_info.used / 1024 / 1024, 1),
                "memory_free_mb": round(mem_info.free / 1024 / 1024, 1),
                "memory_total_mb": round(mem_info.total / 1024 / 1024, 1),
                "temperature_c": temp,
            }
        except ImportError:
            return {"error": "pynvml not installed"}
        except Exception as e:
            return {"error": str(e)}

    # ── Snapshot ──────────────────────────────────────────────────────────────

    def snapshot(self) -> dict:
        """Return current metrics as a JSON-serializable dict."""
        with self._lock:
            gpu = self._get_gpu_metrics()
            uptime = time.monotonic() - self._start_time

            rtf_mean = (
                statistics.mean(self._rtf_values)
                if self._rtf_values else 0.0
            )
            conf_mean = (
                statistics.mean(self._confidence_values)
                if self._confidence_values else 0.0
            )
            noise_mean = (
                statistics.mean(self._noise_levels)
                if self._noise_levels else -60.0
            )
            sim_mean = (
                statistics.mean(self._similarity_values)
                if self._similarity_values else 0.0
            )

            return {
                "uptime_sec": round(uptime, 1),
                "active_sessions": len(self._active_sessions),
                "gpu": gpu,
                "latency": {
                    "partial_ms": {
                        "p50": round(self.partial_latency.p50, 1),
                        "p95": round(self.partial_latency.p95, 1),
                        "p99": round(self.partial_latency.p99, 1),
                        "mean": round(self.partial_latency.mean, 1),
                    },
                    "final_ms": {
                        "p50": round(self.final_latency.p50, 1),
                        "p95": round(self.final_latency.p95, 1),
                        "p99": round(self.final_latency.p99, 1),
                        "mean": round(self.final_latency.mean, 1),
                    },
                },
                "rtf": {
                    "mean": round(rtf_mean, 3),
                    "target": "< 0.25",
                    "status": "ok" if rtf_mean < 0.25 else "slow",
                },
                "chunks": {
                    "total": self._chunks_total,
                    "dropped": self._chunks_dropped,
                    "verified": self._chunks_verified,
                    "drop_rate_pct": round(
                        100 * self._chunks_dropped / max(self._chunks_total, 1), 2
                    ),
                },
                "asr": {
                    "avg_confidence": round(conf_mean, 3),
                },
                "audio": {
                    "avg_noise_db": round(noise_mean, 1),
                    "avg_speaker_similarity": round(sim_mean, 3),
                },
            }
