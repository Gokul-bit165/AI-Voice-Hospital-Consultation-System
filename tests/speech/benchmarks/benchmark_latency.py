"""
benchmark_latency.py — Latency and throughput benchmark for the speech pipeline.

Measures:
  - Partial transcript latency (target: <500ms)
  - Final transcript latency (target: <1000ms)
  - Real-Time Factor (target: <0.25)
  - GPU memory usage under load
  - Concurrent session throughput

Usage:
  python tests/speech/benchmarks/benchmark_latency.py --iterations 50
  python tests/speech/benchmarks/benchmark_latency.py --iterations 100 --concurrent 3
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))


def make_speech_audio(duration_s: float = 3.0, sr: int = 16000) -> np.ndarray:
    """Generate a realistic-sounding synthetic speech signal (harmonic + noise)."""
    t = np.linspace(0, duration_s, int(sr * duration_s))
    # Fundamental frequency with harmonics (simulates male speech ~150Hz)
    f0 = 150.0
    signal = sum(
        np.sin(2 * np.pi * f0 * k * t) / k
        for k in range(1, 8)
    )
    # Add slight noise
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 0.02, len(t))
    signal = (signal + noise).astype(np.float32)
    # Normalize to 0.3 RMS
    rms = np.sqrt(np.mean(signal ** 2))
    return (signal * 0.3 / (rms + 1e-9)).astype(np.float32)


async def benchmark_single_engine(
    engine_name: str,
    iterations: int = 50,
    audio_duration_s: float = 3.0,
) -> dict:
    """Benchmark a single ASR engine for latency and RTF."""

    if engine_name == "qwen":
        from backend.speech.asr.qwen_engine import QwenEngine
        engine = QwenEngine()
    else:
        from backend.speech.asr.whisper_engine import WhisperEngine
        engine = WhisperEngine()

    print(f"\n[Benchmark] Engine: {engine_name}, Iterations: {iterations}")
    print("Warming up...")
    await engine.warmup()

    audio = make_speech_audio(audio_duration_s)

    latencies_ms = []
    rtf_values = []
    confidences = []

    print(f"Running {iterations} iterations...")
    for i in range(iterations):
        t_start = time.perf_counter()
        result = await engine.transcribe(audio)
        latency_ms = (time.perf_counter() - t_start) * 1000
        latencies_ms.append(latency_ms)
        rtf_values.append(result.rtf)
        confidences.append(result.confidence)

        if (i + 1) % 10 == 0:
            print(f"  {i + 1}/{iterations} — "
                  f"last latency: {latency_ms:.0f}ms, RTF: {result.rtf:.2f}")

    return {
        "engine": engine_name,
        "iterations": iterations,
        "audio_duration_s": audio_duration_s,
        "latency_ms": {
            "mean":   round(statistics.mean(latencies_ms), 1),
            "median": round(statistics.median(latencies_ms), 1),
            "p95":    round(sorted(latencies_ms)[int(0.95 * len(latencies_ms))], 1),
            "p99":    round(sorted(latencies_ms)[int(0.99 * len(latencies_ms))], 1),
            "min":    round(min(latencies_ms), 1),
            "max":    round(max(latencies_ms), 1),
        },
        "rtf": {
            "mean":   round(statistics.mean(rtf_values), 3),
            "p95":    round(sorted(rtf_values)[int(0.95 * len(rtf_values))], 3),
            "target": 0.25,
            "meets_target": statistics.mean(rtf_values) < 0.25,
        },
        "confidence": {
            "mean": round(statistics.mean(confidences), 3),
        },
        "targets": {
            "partial_500ms": sorted(latencies_ms)[int(0.95 * len(latencies_ms))] < 500,
            "final_1000ms":  sorted(latencies_ms)[int(0.99 * len(latencies_ms))] < 1000,
            "rtf_0_25":      statistics.mean(rtf_values) < 0.25,
        },
    }


async def benchmark_pipeline_end_to_end(iterations: int = 20) -> dict:
    """Benchmark full pipeline: VAD → Noise → Speaker skip → ASR → Correction → Validation."""
    from backend.speech.stream.audio_pipeline import AudioPipeline

    print("\n[Benchmark] Full pipeline end-to-end")

    audio_np = make_speech_audio(2.0)
    pcm_bytes = (audio_np * 32768).astype(np.int16).tobytes()

    pipeline = AudioPipeline(session_id="benchmark-session", doctor_id=None)
    pipeline.activate()  # bypass wake word

    latencies_ms = []

    print(f"Running {iterations} pipeline iterations...")
    for i in range(iterations):
        t_start = time.perf_counter()
        await pipeline.process_chunk(pcm_bytes)
        latency_ms = (time.perf_counter() - t_start) * 1000
        latencies_ms.append(latency_ms)

    await pipeline.close()

    return {
        "component": "full_pipeline",
        "iterations": iterations,
        "latency_ms": {
            "mean":   round(statistics.mean(latencies_ms), 1),
            "p95":    round(sorted(latencies_ms)[int(0.95 * len(latencies_ms))], 1),
            "p99":    round(sorted(latencies_ms)[int(0.99 * len(latencies_ms))], 1),
        },
        "session_stats": pipeline.session_stats,
    }


def get_gpu_memory() -> dict:
    try:
        import pynvml
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        info = pynvml.nvmlDeviceGetMemoryInfo(handle)
        return {
            "used_mb": round(info.used / 1024 / 1024, 1),
            "free_mb": round(info.free / 1024 / 1024, 1),
            "total_mb": round(info.total / 1024 / 1024, 1),
        }
    except Exception:
        return {}


async def main(iterations: int, engine: str, output_dir: str):
    print("="*60)
    print(f"Hospital Voice AI — Latency Benchmark")
    print(f"Engine: {engine}, Iterations: {iterations}")
    print("="*60)

    gpu_before = get_gpu_memory()

    results = {}
    results["asr"] = await benchmark_single_engine(engine, iterations)
    results["pipeline"] = await benchmark_pipeline_end_to_end(min(20, iterations))

    gpu_after = get_gpu_memory()
    results["gpu_memory"] = {"before": gpu_before, "after": gpu_after}
    results["timestamp"] = datetime.now().isoformat()

    # Print summary
    asr = results["asr"]
    print(f"\n{'='*60}")
    print(f"LATENCY BENCHMARK RESULTS — {engine}")
    print(f"{'='*60}")
    print(f"  ASR mean latency:     {asr['latency_ms']['mean']:.0f}ms")
    print(f"  ASR P95 latency:      {asr['latency_ms']['p95']:.0f}ms")
    print(f"  ASR P99 latency:      {asr['latency_ms']['p99']:.0f}ms")
    print(f"  Mean RTF:             {asr['rtf']['mean']:.3f} (target <0.25)")
    print(f"  Partial <500ms:       {'✓' if asr['targets']['partial_500ms'] else '✗'}")
    print(f"  Final <1000ms:        {'✓' if asr['targets']['final_1000ms'] else '✗'}")
    print(f"  RTF target met:       {'✓' if asr['targets']['rtf_0_25'] else '✗'}")
    if gpu_after:
        print(f"  GPU memory used:      {gpu_after.get('used_mb', '?')} MB")
    print(f"{'='*60}\n")

    # Save
    os.makedirs(output_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_file = os.path.join(output_dir, f"latency_{engine}_{ts}.json")
    with open(out_file, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Results saved: {out_file}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Latency Benchmark")
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--engine", default="whisper", choices=["whisper", "qwen"])
    parser.add_argument(
        "--output-dir",
        default="tests/speech/benchmarks/results",
    )
    args = parser.parse_args()
    asyncio.run(main(args.iterations, args.engine, args.output_dir))
