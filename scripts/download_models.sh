#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════
# download_models.sh — Pre-download all speech engine models
#
# Run ONCE before first docker compose up to populate the
# models_cache volume. Subsequent starts use cached models.
#
# Usage:
#   chmod +x scripts/download_models.sh
#   ./scripts/download_models.sh
#
# Or inside the container:
#   docker compose run --rm speech bash /app/scripts/download_models.sh
# ════════════════════════════════════════════════════════════════

set -euo pipefail

MODELS_DIR="${MODELS_DIR:-/models}"
echo "═══════════════════════════════════════════════════"
echo " Hospital Voice AI — Model Downloader"
echo " Target directory: $MODELS_DIR"
echo "═══════════════════════════════════════════════════"

# ── 1. Faster-Whisper large-v3 ────────────────────────────────────────────────
echo ""
echo "[1/4] Downloading Faster-Whisper large-v3..."
WHISPER_DIR="$MODELS_DIR/whisper"
mkdir -p "$WHISPER_DIR"

if [ ! -f "$WHISPER_DIR/model.bin" ]; then
    python3 -c "
from huggingface_hub import snapshot_download
snapshot_download(
    repo_id='Systran/faster-whisper-large-v3',
    local_dir='$WHISPER_DIR',
    ignore_patterns=['*.msgpack', '*.h5', 'flax_model*', 'tf_model*'],
)
print('Whisper large-v3 downloaded.')
"
else
    echo "  → Already cached: $WHISPER_DIR/model.bin"
fi

# ── 2. SpeechBrain ECAPA-TDNN ─────────────────────────────────────────────────
echo ""
echo "[2/4] Downloading SpeechBrain ECAPA-TDNN speaker model..."
SPEAKER_DIR="$MODELS_DIR/speaker"
mkdir -p "$SPEAKER_DIR"

if [ ! -d "$SPEAKER_DIR/speechbrain" ]; then
    python3 -c "
from speechbrain.inference.speaker import SpeakerRecognition
SpeakerRecognition.from_hparams(
    source='speechbrain/spkrec-ecapa-voxceleb',
    savedir='$SPEAKER_DIR',
)
print('ECAPA-TDNN downloaded.')
"
else
    echo "  → Already cached: $SPEAKER_DIR"
fi

# ── 3. DeepFilterNet3 ─────────────────────────────────────────────────────────
echo ""
echo "[3/4] Downloading DeepFilterNet3..."
python3 -c "
try:
    from df.enhance import init_df
    model, df_state, _ = init_df(config_allow_defaults=True)
    print('DeepFilterNet3 downloaded.')
except Exception as e:
    print(f'DeepFilterNet3 download warning: {e}')
    print('Will use spectral subtraction fallback.')
"

# ── 4. Qwen2.5-3B-Instruct GGUF ──────────────────────────────────────────────
echo ""
echo "[4/4] Downloading Qwen2.5-3B-Instruct GGUF (Q4_K_M quantization)..."
LLM_DIR="$MODELS_DIR/llm"
mkdir -p "$LLM_DIR"
LLM_FILE="$LLM_DIR/qwen2.5-3b-instruct.Q4_K_M.gguf"

if [ ! -f "$LLM_FILE" ]; then
    python3 -c "
from huggingface_hub import hf_hub_download
path = hf_hub_download(
    repo_id='Qwen/Qwen2.5-3B-Instruct-GGUF',
    filename='qwen2.5-3b-instruct-q4_k_m.gguf',
    local_dir='$LLM_DIR',
)
import os, shutil
target = '$LLM_FILE'
if path != target:
    shutil.copy(path, target)
print(f'Qwen2.5-3B GGUF downloaded: {target}')
"
else
    echo "  → Already cached: $LLM_FILE"
fi

echo ""
echo "═══════════════════════════════════════════════════"
echo " All models downloaded successfully."
echo " Models directory: $MODELS_DIR"
du -sh "$MODELS_DIR"/* 2>/dev/null || true
echo "═══════════════════════════════════════════════════"
