"""
benchmark_wer.py — WER and accuracy benchmark for ASR engines.

Usage:
  python tests/speech/benchmarks/benchmark_wer.py --engine whisper
  python tests/speech/benchmarks/benchmark_wer.py --engine qwen
  python tests/speech/benchmarks/benchmark_wer.py --engine whisper --audio-dir tests/speech/audio_samples/

Creates results file: tests/speech/benchmarks/results/wer_results_{engine}_{timestamp}.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Tuple

import numpy as np

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))


# ── Test cases (built-in if no audio files provided) ─────────────────────────

SYNTHETIC_TEST_CASES = [
    {
        "id": "doctor_english_01",
        "description": "Clean English prescription",
        "reference": "Continue Metformin 500mg twice daily after food for 3 months",
        "category": "doctor_english",
    },
    {
        "id": "tanglish_01",
        "description": "Tanglish with suffix",
        "reference": "Give patient Amoxicillin 500mg three times daily for 5 days",
        "category": "tanglish",
    },
    {
        "id": "medical_abbrev_01",
        "description": "Medical abbreviations",
        "reference": "Metformin 1000mg BD, HbA1c review after 3 months",
        "category": "medical_terms",
    },
    {
        "id": "hospital_drugs_01",
        "description": "Multi-drug prescription",
        "reference": "Atorvastatin 20mg OD at night, Amlodipine 5mg OD morning, Pantoprazole 40mg before breakfast",
        "category": "multi_drug",
    },
]


def compute_wer(reference: str, hypothesis: str) -> float:
    """Compute Word Error Rate between reference and hypothesis."""
    ref_words = reference.lower().split()
    hyp_words = hypothesis.lower().split()

    if not ref_words:
        return 0.0 if not hyp_words else 1.0

    # Dynamic programming edit distance
    d = [[0] * (len(hyp_words) + 1) for _ in range(len(ref_words) + 1)]
    for i in range(len(ref_words) + 1):
        d[i][0] = i
    for j in range(len(hyp_words) + 1):
        d[0][j] = j

    for i in range(1, len(ref_words) + 1):
        for j in range(1, len(hyp_words) + 1):
            cost = 0 if ref_words[i - 1] == hyp_words[j - 1] else 1
            d[i][j] = min(
                d[i - 1][j] + 1,       # deletion
                d[i][j - 1] + 1,       # insertion
                d[i - 1][j - 1] + cost # substitution
            )

    return d[len(ref_words)][len(hyp_words)] / len(ref_words)


def text_to_audio(text: str, sr: int = 16000) -> np.ndarray:
    """
    Generate synthetic audio using edge-tts for benchmark testing.
    Falls back to silence if edge-tts not available.
    """
    try:
        import edge_tts
        import io
        import asyncio
        import soundfile as sf

        async def _tts():
            communicate = edge_tts.Communicate(text, "en-IN-NeerjaNeural")
            audio_data = b""
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio_data += chunk["data"]
            return audio_data

        audio_bytes = asyncio.run(_tts())
        audio_np, file_sr = sf.read(io.BytesIO(audio_bytes), dtype="float32")
        if file_sr != sr:
            from scipy.signal import resample_poly
            from math import gcd
            g = gcd(sr, file_sr)
            audio_np = resample_poly(audio_np, sr // g, file_sr // g)
        return audio_np.astype(np.float32)
    except Exception:
        # Fallback: silence (WER will be high, but benchmark runs)
        return np.zeros(int(sr * 3), dtype=np.float32)


async def run_benchmark(
    engine_name: str,
    audio_dir: str = None,
    output_dir: str = None,
) -> dict:
    """Run WER benchmark on all test cases."""

    # Load ASR engine
    if engine_name == "qwen":
        from backend.speech.asr.qwen_engine import QwenEngine
        engine = QwenEngine()
    else:
        from backend.speech.asr.whisper_engine import WhisperEngine
        engine = WhisperEngine()

    print(f"\n{'='*60}")
    print(f"WER Benchmark — Engine: {engine_name}")
    print(f"{'='*60}")

    results = []

    # Use provided audio files if available
    test_cases = []
    if audio_dir and os.path.exists(audio_dir):
        import soundfile as sf
        for wav_file in sorted(Path(audio_dir).glob("*.wav")):
            ref_file = wav_file.with_suffix(".txt")
            if ref_file.exists():
                reference = ref_file.read_text().strip()
                audio_np, _ = sf.read(str(wav_file), dtype="float32")
                test_cases.append({
                    "id": wav_file.stem,
                    "audio": audio_np,
                    "reference": reference,
                    "description": wav_file.name,
                    "category": "real_audio",
                })
    else:
        print("No audio files provided — generating synthetic test audio via TTS")
        for tc in SYNTHETIC_TEST_CASES:
            audio_np = text_to_audio(tc["reference"])
            tc["audio"] = audio_np
            test_cases.append(tc)

    total_wer = 0.0
    total_latency = 0.0

    for tc in test_cases:
        t_start = time.perf_counter()
        result = await engine.transcribe(tc["audio"])
        latency_ms = (time.perf_counter() - t_start) * 1000

        wer = compute_wer(tc["reference"], result.text)
        total_wer += wer
        total_latency += latency_ms

        status = "✓" if wer < 0.1 else ("△" if wer < 0.2 else "✗")
        print(f"\n[{status}] {tc['id']} ({tc.get('category', 'unknown')})")
        print(f"  Reference:  {tc['reference']}")
        print(f"  Hypothesis: {result.text}")
        print(f"  WER: {wer:.1%} | Confidence: {result.confidence:.2f} | "
              f"Latency: {latency_ms:.0f}ms | RTF: {result.rtf:.2f}")

        results.append({
            "id": tc["id"],
            "category": tc.get("category"),
            "reference": tc["reference"],
            "hypothesis": result.text,
            "wer": wer,
            "confidence": result.confidence,
            "latency_ms": latency_ms,
            "rtf": result.rtf,
        })

    avg_wer = total_wer / len(test_cases) if test_cases else 0.0
    avg_latency = total_latency / len(test_cases) if test_cases else 0.0

    summary = {
        "engine": engine_name,
        "timestamp": datetime.now().isoformat(),
        "n_samples": len(test_cases),
        "avg_wer": round(avg_wer, 4),
        "avg_wer_pct": round(avg_wer * 100, 2),
        "avg_latency_ms": round(avg_latency, 1),
        "target_wer_pct": 5.0,
        "target_met": avg_wer * 100 < 5.0,
        "results": results,
    }

    print(f"\n{'='*60}")
    print(f"SUMMARY: {engine_name}")
    print(f"  Average WER:     {avg_wer:.1%} (target: <5%)")
    print(f"  Average Latency: {avg_latency:.0f}ms")
    print(f"  Target met:      {'YES ✓' if summary['target_met'] else 'NO ✗'}")
    print(f"{'='*60}\n")

    # Save results
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_file = os.path.join(output_dir, f"wer_{engine_name}_{ts}.json")
        with open(out_file, "w") as f:
            json.dump(summary, f, indent=2)
        print(f"Results saved: {out_file}")

    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WER Benchmark for Speech Engines")
    parser.add_argument("--engine", default="whisper", choices=["whisper", "qwen"])
    parser.add_argument("--audio-dir", default=None, help="Directory with .wav + .txt reference files")
    parser.add_argument(
        "--output-dir",
        default="tests/speech/benchmarks/results",
        help="Directory to save results JSON"
    )
    args = parser.parse_args()

    asyncio.run(run_benchmark(args.engine, args.audio_dir, args.output_dir))
