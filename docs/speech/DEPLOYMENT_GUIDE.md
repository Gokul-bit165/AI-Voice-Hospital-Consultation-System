# Production Hospital Deployment Guide — Speech AI Subsystem

This document provides step-by-step instructions for deploying the Speech-to-Text microservice in clinical environments (Apollo, Fortis, AIIMS, and poly-clinics).

---

## 🏥 Deployment Profiles

Select the appropriate deployment mode in `config/speech_config.yaml` or set `HOSPITAL_DEPLOYMENT_MODE`:

| Mode | Target Environment | Concurrent Sessions | Max VRAM Target | Strategy |
| :--- | :--- | :---: | :---: | :--- |
| `clinic_single` | Single Doctor Clinic | 1 | ~7.5 GB | Lowest latency, full LLM offload |
| `hospital_medium` | Poly-clinic (5 OPDs) | 5 | ~9.0 GB | Adaptive VRAM management, speech rate buffer |
| `hospital_large` | Large Hospital (20 OPDs) | 20 | ~10.5 GB | Priority GPU scheduling, active speech streams |

---

## ⚡ Hardware Requirements

- **GPU**: NVIDIA RTX 3060 (12GB VRAM) minimum (Ampere / Ada / Hopper architecture)
- **CUDA**: CUDA 12.1+ / cuDNN 8+
- **CPU**: 8+ Physical Cores (for DeepFilterNet3 and Silero VAD CPU processing)
- **RAM**: 16 GB System Memory
- **Disk**: 20 GB SSD storage (for pre-cached model weights)

---

## 🚀 Quick Start Deployment

### Step 1: Pre-cache Models
```bash
chmod +x scripts/download_models.sh
./scripts/download_models.sh
```

### Step 2: Configure Environment (`.env`)
```ini
HOSPITAL_DEPLOYMENT_MODE=hospital_medium
JWT_SECRET_KEY=your_production_jwt_secret_key_here
SPEECH_PORT=8001
ENCRYPT_EMBEDDINGS_AT_REST=true
```

### Step 3: Launch with Docker Compose
```bash
docker compose -f docker/docker-compose.yml up --build -d
```

### Step 4: Verify Deployment Health
```bash
curl -f http://localhost:8001/api/v1/speech/health/detailed
```

---

## 📊 Prometheus & Grafana Monitoring

- **Prometheus Metrics**: `GET http://localhost:8001/api/v1/speech/metrics/prometheus`
- **CSV Export**: `GET http://localhost:8001/api/v1/speech/metrics/export.csv`

---

## 🔒 Security & HIPAA Compliance

1. **Encryption at Rest**: All stored speaker embeddings in SQLite (`speech.db`) are encrypted using AES-256-GCM.
2. **PII/PHI Sanitization**: Log lines automatically redact phone numbers, email addresses, and national IDs.
3. **Replay & Rate Limiting**: Anti-replay nonce validation and token bucket rate limits active on WebSocket control messages.
