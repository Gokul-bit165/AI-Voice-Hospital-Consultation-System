"""
prometheus_exporter.py — Prometheus Exporter & CSV Metric Log Generator (Priority 14).

Exposes Prometheus format metrics at `/api/v1/speech/metrics/prometheus` for Grafana dashboards.
Also generates exportable CSV metric reports at `/api/v1/speech/metrics/export.csv`.
"""
from __future__ import annotations

import io
import csv
import logging
from typing import Response

from backend.speech.monitoring.metrics import MetricsCollector

logger = logging.getLogger(__name__)


def generate_prometheus_metrics() -> str:
    """Generate Prometheus-formatted plain text metrics."""
    metrics = MetricsCollector.get_instance()
    snap = metrics.snapshot()

    lines = []
    lines.append("# HELP speech_uptime_seconds Total service uptime in seconds")
    lines.append("# TYPE speech_uptime_seconds counter")
    lines.append(f"speech_uptime_seconds {snap.get('uptime_sec', 0)}")

    lines.append("# HELP speech_active_sessions Count of active WebSocket streaming sessions")
    lines.append("# TYPE speech_active_sessions gauge")
    lines.append(f"speech_active_sessions {snap.get('active_sessions', 0)}")

    gpu = snap.get("gpu", {})
    if "gpu_util_pct" in gpu:
        lines.append("# HELP speech_gpu_utilization_percent GPU compute utilization percent")
        lines.append("# TYPE speech_gpu_utilization_percent gauge")
        lines.append(f"speech_gpu_utilization_percent {gpu['gpu_util_pct']}")

        lines.append("# HELP speech_gpu_memory_used_mb GPU memory allocated in MB")
        lines.append("# TYPE speech_gpu_memory_used_mb gauge")
        lines.append(f"speech_gpu_memory_used_mb {gpu['memory_used_mb']}")

    lat = snap.get("latency", {})
    if "final_ms" in lat:
        lines.append("# HELP speech_latency_final_p95_ms P95 latency for final transcripts in ms")
        lines.append("# TYPE speech_latency_final_p95_ms gauge")
        lines.append(f"speech_latency_final_p95_ms {lat['final_ms']['p95']}")

    rtf = snap.get("rtf", {})
    if "mean" in rtf:
        lines.append("# HELP speech_rtf_mean Real-time factor mean")
        lines.append("# TYPE speech_rtf_mean gauge")
        lines.append(f"speech_rtf_mean {rtf['mean']}")

    return "\n".join(lines) + "\n"


def generate_csv_metrics() -> str:
    """Generate CSV export of current performance metrics."""
    metrics = MetricsCollector.get_instance()
    snap = metrics.snapshot()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Metric", "Value", "Unit"])

    writer.writerow(["Uptime", snap.get("uptime_sec", 0), "seconds"])
    writer.writerow(["Active Sessions", snap.get("active_sessions", 0), "count"])

    gpu = snap.get("gpu", {})
    if "gpu_util_pct" in gpu:
        writer.writerow(["GPU Utilization", gpu["gpu_util_pct"], "%"])
        writer.writerow(["GPU Memory Used", gpu["memory_used_mb"], "MB"])

    lat = snap.get("latency", {}).get("final_ms", {})
    if "p95" in lat:
        writer.writerow(["P50 Latency", lat.get("p50", 0), "ms"])
        writer.writerow(["P95 Latency", lat.get("p95", 0), "ms"])
        writer.writerow(["P99 Latency", lat.get("p99", 0), "ms"])

    return output.getvalue()
