# 🏥 MetroVoice AI — Hospital Consultation System

> **An AI-powered, voice-first clinical consultation platform** that lets doctors dictate, prescribe, and query patient history hands-free — built with FastAPI, Next.js, Whisper, ChromaDB, Gemini/OpenAI, and a GPU-accelerated real-time speech engine.

---

## 📋 Table of Contents

- [What This System Does](#-what-this-system-does)
- [System Interface & Workflow](#-system-interface--patient-workflow)
- [Architecture Overview](#-architecture-overview)
- [Hierarchical Agent Architecture & Orchestration](#-hierarchical-agent-architecture--orchestration)
- [Core Security: Patient Data Isolation](#-core-principle--patient-data-isolation)
- [Directory Structure](#-directory-structure)
- [Tech Stack](#-tech-stack)
- [Environment Variables](#-required-environment-variables)
- [Quick Start Guide](#-quick-start-guide)
- [Feature Walkthrough](#-feature-walkthrough)
- [Speech Engine Deep Dive](#-speech-engine-deep-dive)
- [AI Clinical Agent](#-ai-clinical-agent-clinicalagent)
- [My POV: Gaps & Strengths](#-my-pov-gaps--strengths-as-a-prototype)
- [Road to a Real Hospital Product](#-road-to-a-real-hospital-product)

---

## 🧠 What This System Does

MetroVoice AI is a **full-stack prototype** of a voice-driven hospital consultation system. A doctor walks into a consultation room, says *"Hello Doctor, begin consultation"*, and from that moment forward, the AI handles:

- **Real-time speech transcription** with medical vocabulary correction
- **Automatic SOAP note generation** from free dictation
- **Voice-triggered prescription creation** with drug-allergy safety checks
- **Semantic search over a patient's entire scanned medical history** (RAG)
- **Printable, QR-coded prescription PDFs** generated in seconds
- **Patient registration via OCR** — scan a government ID and demographic fields auto-fill

All of this is wired into a clean multi-role web portal (Doctor / Reception / Admin) backed by encrypted PostgreSQL storage and patient-isolated ChromaDB vector collections.

---

## 🖥️ System Interface & Patient Workflow

#### 1. Secure Clinical Workspace Login
Role-based login interface for Doctor, Receptionist, and Admin desks with quick test links.
![MetroVoice Portal Login](screenshots/01_login_portal.png)

---

#### 2. Doctor's Patient Queue Dashboard
Live metrics (patients waiting, prescriptions today, OCR records, session length), daily checklist, and clinical guides.
![Doctor's Patient Queue](screenshots/05_doctor_queue_dashboard.png)

---

#### 3. Voice Consultation & Live Dictation
Activate the speech system to capture live clinical dictation — vitals, symptoms, diagnoses, medications — in real-time with live caption display.
![Voice Dictation & Speech System](screenshots/04_voice_dictation_listening.png)

---

#### 4. Patient Scribe & Medication Guide Workspace
Consolidated workspace: patient demographics, BMI, allergy panel, dynamic Prescription Medication Guide, and persistent AI Clinical Agent sidebar.
![Voice Consultation Room & Medication Guide](screenshots/02_voice_consultation_dashboard.png)

---

#### 5. Standalone AI Clinical Agent (Isolated Patient RAG)
Dedicated expanded layout for complex agent queries (history summaries, allergy reviews, drug-safety checks) powered by ChromaDB RAG with full tool-call transparency.
![Standalone Clinical Agent Workspace](screenshots/03_clinical_agent_standalone.png)

---

#### 6. Prescription Print Preview
Print-ready PDF with doctor credentials, patient demographics, QR-code validation, Rx table (strength / frequency / duration / instructions), and signature block.
![Prescription Print Preview](screenshots/06_prescription_print_preview.png)

---

## 🏗️ Architecture Overview

```
+------------------------------------------------------------------+
|                   Next.js Frontend (Port 3000)                   |
|  Doctor | Reception | Admin dashboards  TanStack Query           |
|  Live captions  AgentMessageBubble  TimeSeriesChart              |
+---------------------------+--------------------------------------+
                            | REST + SSE + WebSocket
+---------------------------v--------------------------------------+
|                  FastAPI Backend (Port 8000)                     |
|                                                                  |
|  +----------+  +----------+  +----------+  +----------+         |
|  |   Auth   |  | Patients |  |  Visits  |  |   RAG    |         |
|  |  (JWT)   |  |  (CRUD)  |  |  (SOAP)  |  |(ChromaDB)|         |
|  +----------+  +----------+  +----------+  +----------+         |
|  +----------+  +----------+  +----------+  +----------+         |
|  |  Voice   |  |   OCR    |  |  Prescrp |  |  Admin   |         |
|  | Command  |  |(Paddle / |  |  (PDF)   |  | API Keys |         |
|  |(Whisper/ |  | Gemini)  |  |ReportLab)|  |  Audit   |         |
|  | Groq)    |  +----------+  +----------+  +----------+         |
|  +----------+                                                    |
|                                                                  |
|  +----------------------------------------------------------+    |
|  |          ClinicalAgent (Gemini / OpenAI)                 |    |
|  |  Tools: search_patient_history  get_patient_profile      |    |
|  |  check_drug_allergy  get_recent_prescriptions            |    |
|  |  get_visit_timeline  general_medical_knowledge           |    |
|  |  +----------------------------------------------------------+    |
+---------------------------+--------------------------------------+
                            |
+---------------------------v--------------------------------------+
|            Speech Engine (Port 8001 - GPU)                      |
|                                                                  |
|  Silero VAD -> DeepFilterNet3 -> ECAPA-TDNN Speaker Verify      |
|  -> Faster-Whisper large-v3 -> Medical LLM Corrector            |
|  -> Wake Word Detector -> WebSocket Audio Stream                |
+---------------------------+--------------------------------------+
                            |
+---------------------------v--------------------------------------+
|  PostgreSQL (Port 5435)   |   ChromaDB (Local)                  |
|  AES-256 encrypted PHI    |   Patient-isolated collections      |
+------------------------------------------------------------------+
```

---

## 🤖 Hierarchical Agent Architecture & Orchestration

MetroVoice AI utilizes a **hierarchical, multi-agent orchestration pattern** to partition responsibilities between high-speed signal processing, deterministic medical verification, structured clinical scribing, and safety-bounded clinical reasoning.

### 📐 Hierarchical Agent Flow Diagram

```mermaid
graph TD
    %% Client Tier
    subgraph UI ["Client Layer (Next.js 14 Web Portal)"]
        DoctorUI["Doctor Consultation Workspace"]
        CaptionsUI["Live Caption & Dictation Stream"]
        AgentUI["Clinical Agent Interactive Sidebar"]
    end

    %% Tier 1: Master Orchestrator
    subgraph MasterTier ["Tier 1: Master Session & Audio Orchestrator"]
        Gateway["FastAPI Gateway & Audio Pipeline Orchestrator"]
        SessionMgr["Session Context & State Manager (10-Turn Window)"]
        WakeWordRouter{"Intent & Wake Word Router"}
    end

    %% Tier 2: Specialized Domain Agents
    subgraph AgentTier ["Tier 2: Specialized Domain Agents"]
        direction TB
        SpeechAgent["Speech & Speaker Agent<br/>(VAD + Noise + ECAPA + Whisper + LLM Corrector)"]
        ScribeAgent["AI Medical Scribe Agent<br/>(Continuous SOAP & Vitals Extractor)"]
        ClinicalAgent["AI Clinical Reasoning Agent<br/>(Gemini/OpenAI Native Tool-Calling Loop)"]
        RxAgent["Prescription & Safety Agent<br/>(Rx Parser + RapidFuzz Formulary Matcher)"]
        OCRAgent["Multimodal Document Agent<br/>(Gemini Vision / PaddleOCR / EasyOCR Pipeline)"]
    end

    %% Tier 3: Deterministic Sub-Agent Tools & Worker Services
    subgraph ToolTier ["Tier 3: Deterministic Sub-Agent Tools & Storage"]
        ChromaRAG["ChromaDB Patient-Isolated Vector DB<br/>(patient_{uuid}_collection)"]
        EncryptedDB["Encrypted PostgreSQL (AES-256 Fernet)<br/>(Patients, Visits, Prescriptions, Timeline)"]
        SafetyChecker["Drug-Allergy Cross-Reactivity Validator"]
        PDFGenerator["ReportLab PDF & QR Code Engine"]
        AuditService["Audit Trail & API Key Controller"]
    end

    %% Interactions & Data Flow
    UI -->|Raw Audio Stream / REST / SSE| Gateway
    Gateway --> SessionMgr
    SessionMgr --> WakeWordRouter

    %% Speech Pipeline
    WakeWordRouter -->|"Live Mic Audio"| SpeechAgent
    SpeechAgent -->|"Verified Clinical Transcript"| CaptionsUI
    SpeechAgent -->|"Live Consultation Stream"| ScribeAgent

    %% Scribe Flow
    ScribeAgent -->|"Auto-Generated SOAP + Vitals"| DoctorUI
    ScribeAgent -->|"Persist Visit Notes"| EncryptedDB

    %% Prescription Flow
    WakeWordRouter -->|"'generate prescription' Trigger"| RxAgent
    RxAgent -->|"Verify Drug Safety & Allergy"| SafetyChecker
    SafetyChecker -->|"Query Patient Allergies"| EncryptedDB
    RxAgent -->|"Build Signed PDF"| PDFGenerator
    PDFGenerator -->|"QR Prescription Preview"| DoctorUI

    %% Clinical Agent Multi-Turn Loop
    AgentUI -->|"Doctor Question / Chat Query"| ClinicalAgent
    ClinicalAgent -->|"1. search_patient_history"| ChromaRAG
    ClinicalAgent -->|"2. get_patient_profile / timeline"| EncryptedDB
    ClinicalAgent -->|"3. check_drug_allergy"| SafetyChecker
    ClinicalAgent -->|"Log Execution Step & Tokens"| AuditService
    ClinicalAgent -->|"SSE Stream (Thought -> Tool -> Answer)"| AgentUI

    %% OCR Flow
    UI -->|"Upload Medical Record / ID"| OCRAgent
    OCRAgent -->|"Extract & Detect Discrepancies"| EncryptedDB
    OCRAgent -->|"Embed & Index Chunks"| ChromaRAG

    %% Styling
    classDef client fill:#1e293b,stroke:#38bdf8,stroke-width:2px,color:#f8fafc;
    classDef orchestrator fill:#0f172a,stroke:#818cf8,stroke-width:2px,color:#f8fafc;
    classDef domainAgent fill:#1e1b4b,stroke:#a855f7,stroke-width:2px,color:#f8fafc;
    classDef tools fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#f8fafc;

    class UI,DoctorUI,CaptionsUI,AgentUI client;
    class MasterTier,Gateway,SessionMgr,WakeWordRouter orchestrator;
    class AgentTier,SpeechAgent,ScribeAgent,ClinicalAgent,RxAgent,OCRAgent domainAgent;
    class ToolTier,ChromaRAG,EncryptedDB,SafetyChecker,PDFGenerator,AuditService tools;
```

---

### 🧩 The Three-Tier Agent Hierarchy

#### 1. Tier 1: Master Session & Intent Orchestrator
- **Entry Point:** [`FastAPI Lifespan`](file:///backend/app/main.py) and [`AudioPipeline`](file:///backend/speech/stream/audio_pipeline.py).
- **Responsibilities:**
  - Manages active WebSocket and SSE connections for real-time bidirectional streaming.
  - Maintains conversation turn memory (10-turn rolling history via [`context_manager.py`](file:///backend/speech/asr/context_manager.py)).
  - Routes inbound events to the appropriate specialized agents based on wake-word triggers (*"hello doctor"*, *"begin consultation"*, *"generate prescription"*).

#### 2. Tier 2: Specialized Domain Agents
- **Speech Processing & Speaker Verification Agent ([`engine.py`](file:///backend/speech/engine.py)):**
  - High-throughput audio pipeline executing Silero VAD (voice activity detection), DeepFilterNet3 (noise reduction), ECAPA-TDNN (doctor biometric speaker verification), Faster-Whisper `large-v3`, and Qwen2.5/Medical LLM post-processing.
- **AI Clinical Reasoning Agent ([`ClinicalAgent`](file:///backend/app/services/agent.py)):**
  - Autonomous multi-turn agent operating over native Gemini function calling / OpenAI tool-calling. Orchestrates document retrieval, timeline synthesis, and clinical safety checks with strict iteration and loop limits.
- **AI Medical Scribe Agent ([`ScribeService`](file:///backend/app/services/scribe.py)):**
  - Continuously processes raw conversation transcripts to extract structured SOAP notes (Subjective, Objective, Assessment, Plan), parsed vital signs (BP, HR, Temp, SpO2), and clinical review flags.
- **Prescription & Safety Agent ([`PrescriptionService`](file:///backend/app/services/prescription.py)):**
  - Parses voice or typed prescription commands, matches medications against a 4,000+ item formulary with RapidFuzz, executes cross-allergy checks, and builds A4 PDF documents with encrypted QR verification.
- **Multimodal Document & OCR Ingestion Agent ([`OCRService`](file:///backend/app/services/ocr.py)):**
  - Implements a 3-tier cascade (`Gemini 1.5 Flash Vision` -> `PaddleOCR` -> `EasyOCR`) to digitize patient records, flag demographic profile discrepancies, and chunk data for vector indexing.

#### 3. Tier 3: Deterministic Sub-Agent Tools & Workers
- **Vector Memory Worker ([`RAGService`](file:///backend/app/services/rag.py)):** Scopes all semantic embedding searches strictly to `patient_{patient_id}_collection` in ChromaDB.
- **Security & Cryptography Worker ([`encryption.py`](file:///backend/app/core/encryption.py)):** Encrypts and decrypts PHI fields using AES-256 (Fernet) at rest.
- **Drug Safety & Formulary Tool:** Deterministic cross-reactivity matrix for medicine allergies and RapidFuzz scoring for exact dosage/medicine matching.
- **Audit & Compliance Worker:** Records detailed step traces, tools used, and response digests to the `AuditLog` table.

---

### 🔄 Multi-Agent Orchestration Lifecycle

```
[Doctor Audio / User Input]
             │
             ▼
    ┌──────────────────┐      Wake Word / Intent
    │ Speech Pipeline  ├──────────────────────────────┐
    │  Orchestrator    │                              │
    └────────┬─────────┘                              │
             │ Real-time text                         │
             ▼                                        ▼
    ┌──────────────────┐                   ┌────────────────────┐
    │ AI Medical Scribe│                   │ Prescription Agent │
    │ (SOAP & Vitals)  │                   │ (Rx Match & Safety)│
    └────────┬─────────┘                   └──────────┬─────────┘
             │                                        │
             ▼                                        ▼
    ┌───────────────────────────────────────────────────────────┐
    │          Clinical Reasoning Agent (ClinicalAgent)         │
    │  - Evaluates Doctor Query via Native Function Calling     │
    │  - Binds Server-Side patient_id Context (Anti-Injection)  │
    │  - Tool Loop: Thought ➔ Tool Call ➔ Observation ➔ Answer  │
    │  - Enforces MAX_CALLS_PER_TOOL=2, TIMEOUT_SECS=28         │
    │  - Streams SSE Events (thinking, tool_call, chunk, done)  │
    └─────────────────────────────┬─────────────────────────────┘
                                  │
                                  ▼
               [Encrypted DB / Chroma RAG / PDF Output]
```

#### Orchestration Highlights
1. **Server-Enforced Tool Binding:** The LLM never receives `patient_id` as a controllable argument; the orchestrator injects verified context at execution time to guarantee patient data isolation.
2. **Loop & Runaway Prevention:** Each tool invocation is throttled to `MAX_CALLS_PER_TOOL = 2` with a global budget of `MAX_ITERATIONS = 6` and a wall-clock timeout of `28 seconds`.
3. **Transparent Execution Stream:** The frontend receives live Server-Sent Events (SSE) detailing exact agent actions (`thinking` ➔ `tool_call` ➔ `observation` ➔ `final_answer_chunk` ➔ `done`), providing doctors with full clinical transparency.

---

## 🔒 Core Principle — Patient Data Isolation

This system implements **strict patient-data partitioning** at every layer:

| Layer | Isolation Method |
|---|---|
| **Vector DB (ChromaDB)** | Each patient has a dedicated collection: `patient_{uuid}_collection`. No shared collections exist. |
| **RAG Queries** | Scoped strictly to the active patient's collection. No cross-patient fallback query paths. |
| **Database Fields** | Allergies, SOAP notes, vitals, OCR text, prescriptions, and conversation logs are **AES-256 (Fernet) encrypted at rest**. |
| **Agent Tool Calls** | `patient_id` is bound server-side at tool execution time — the LLM can never inject or alter which patient is queried. |
| **API Layer** | JWT-authenticated; RBAC enforced per endpoint (Doctor / Reception / Admin). |
| **Audit Trail** | Every agent query is persisted to `AuditLog` — includes tools used, question preview, and final answer preview. |

> **Automated Test:** `python -m unittest backend.tests.test_isolation` verifies zero cross-patient retrieval leakage.

---

## 📂 Directory Structure

```
hospital-voiceAI/
├── frontend/                     # Next.js 14 App Router  TypeScript  TailwindCSS
│   ├── app/
│   │   ├── login/                # Role-based login page
│   │   ├── doctor/               # Doctor queue dashboard
│   │   ├── patient/[id]/         # Patient profile  consultation  upload
│   │   ├── reception/            # Reception directory + voice register
│   │   └── admin/                # Admin system logs
│   ├── components/
│   │   ├── DashboardLayout.tsx   # Shared sidebar + topbar + notifications
│   │   ├── AgentMessageBubble.tsx# AI agent streaming response renderer
│   │   ├── LiveCaption.tsx       # Real-time speech caption overlay
│   │   ├── TimeSeriesChart.tsx   # Vitals trends chart
│   │   └── ProfileDiscrepancies.tsx # OCR-detected vs stored field conflicts
│   └── lib/api.ts                # Typed API client
│
├── backend/
│   ├── app/
│   │   ├── main.py               # FastAPI app + lifespan + CORS + routers
│   │   ├── core/
│   │   │   ├── config.py         # Pydantic settings
│   │   │   ├── encryption.py     # AES-256 Fernet encrypt/decrypt helpers
│   │   │   ├── security.py       # JWT + password hashing
│   │   │   ├── api_keys.py       # Dynamic API key manager (DB-backed)
│   │   │   └── deps.py           # FastAPI dependency injection
│   │   ├── models/models.py      # SQLAlchemy models:
│   │   │                         #   Doctor / Patient / Visit / Prescription
│   │   │                         #   OCRRecord / Embedding / Timeline
│   │   │                         #   AuditLog / ApiKey
│   │   │                         #   PatientRegistrationDraft / ProfileDiscrepancy
│   │   ├── schemas/              # Pydantic v2 request/response schemas
│   │   ├── services/
│   │   │   ├── agent.py          # ClinicalAgent — Gemini + OpenAI tool-calling
│   │   │   ├── voice.py          # STT (Groq Whisper / Gemini) + TTS (Edge-TTS)
│   │   │   ├── ocr.py            # PaddleOCR / EasyOCR / Gemini Vision pipeline
│   │   │   ├── rag.py            # ChromaDB RAG + pluggable embeddings
│   │   │   ├── prescription.py   # Dictation parser + ReportLab PDF builder
│   │   │   ├── scribe.py         # AI Medical Scribe (SOAP note generator)
│   │   │   └── llm_client.py     # Unified LLM client (Gemini/OpenAI/OpenRouter)
│   │   ├── api/v1/endpoints/
│   │   │   ├── auth.py           # Login / me
│   │   │   ├── patients.py       # CRUD + search + allergy + timeline
│   │   │   ├── visits.py         # Visit create / update / SOAP
│   │   │   ├── prescriptions.py  # Generate + retrieve + download PDF
│   │   │   ├── records.py        # File upload + OCR trigger + RAG ingest
│   │   │   ├── voice_command.py  # STT endpoint + TTS synthesis
│   │   │   ├── rag.py            # Agent streaming SSE endpoint
│   │   │   ├── register.py       # OCR-driven patient registration drafts
│   │   │   └── admin.py          # API key management
│   │   └── prompt_templates/     # Externalized prompt text files
│   │
│   └── speech/                   # GPU Speech Engine (standalone microservice)
│       ├── engine.py             # Orchestrator: startup sequence + model preload
│       ├── config.py             # speech_config.yaml -> Pydantic settings
│       ├── asr/
│       │   ├── whisper_engine.py # Faster-Whisper large-v3 (GPU)
│       │   ├── qwen_engine.py    # Qwen2.5 audio engine
│       │   └── context_manager.py# Rolling 10-turn context memory
│       ├── vad/silero_vad.py     # Silero VAD (CPU) — 30ms frames
│       ├── noise/deepfilter.py   # DeepFilterNet3 noise suppression (CPU)
│       ├── speaker/ecapa_speaker.py # ECAPA-TDNN speaker verification (GPU)
│       ├── postprocess/          # Medical LLM corrector + rule-based fallback
│       ├── validation/           # Medicine fuzzy validator (RapidFuzz)
│       └── api/
│           ├── ws_audio.py       # WebSocket audio streaming endpoint
│           ├── speaker_routes.py # Speaker enrollment + verification API
│           └── metrics_routes.py # Real-time pipeline metrics
│
├── config/speech_config.yaml     # Full speech engine runtime configuration
├── docker/
│   ├── docker-compose.yml        # PostgreSQL + GPU speech service
│   └── Dockerfile.speech         # CUDA-enabled speech container
└── storage/                      # Encrypted patient files + generated PDFs
```

---

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | Next.js 14 (App Router), TypeScript, TailwindCSS, TanStack Query, Lucide Icons |
| **Backend API** | FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), asyncpg |
| **Database** | PostgreSQL 15 (Docker), ChromaDB (local persistent) |
| **Encryption** | AES-256 via Fernet (Python `cryptography`) |
| **Auth** | JWT (python-jose), bcrypt password hashing |
| **STT (Cloud)** | Groq `whisper-large-v3-turbo` → Gemini 1.5 Flash fallback |
| **STT (Local GPU)** | Faster-Whisper `large-v3` (float16, CUDA), Qwen2.5 audio |
| **TTS** | Microsoft Edge TTS (edge-tts, no API key required) |
| **VAD** | Silero VAD (PyTorch, CPU) |
| **Noise Suppression** | DeepFilterNet3 (CPU, preserves VRAM for Whisper) |
| **Speaker Verification** | ECAPA-TDNN (SpeechBrain, GPU) |
| **LLM Agent** | Google Gemini 1.5 Flash / GPT-4o-mini (native function calling) |
| **RAG / Embeddings** | ChromaDB, `text-embedding-3-small` / Gemini `text-embedding-004` |
| **OCR** | PaddleOCR -> EasyOCR -> Gemini Vision (3-tier fallback) |
| **PDF Generation** | ReportLab (A4 prescriptions with native QR codes) |
| **Medicine NLP** | RapidFuzz C++ fuzzy matching against 4,000+ drug vocabulary |
| **Containerization** | Docker Compose, NVIDIA Container Runtime (GPU speech) |

---

## ⚙️ Required Environment Variables

Create a `.env` file in the `backend/` directory:

```env
# LLM Provider (gemini or openai)
LLM_PROVIDER=gemini

# API Keys (at least one required)
GEMINI_API_KEY=your-google-gemini-api-key
OPENAI_API_KEY=your-openai-api-key           # Also accepts OpenRouter sk-or-... keys
GROQ_API_KEY=your-groq-api-key               # For Groq Whisper STT (fast + free tier)

# PostgreSQL Database
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5435/hospital_voiceai

# AES-256 Encryption Key
# Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
ENCRYPTION_KEY=8fKx_ZJvW9-B_T_zKz7X5d9G7O5l_G3vW2m_K1o_zX4=

# JWT
JWT_SECRET_KEY=supersecretjwtkeyforhospitalvoiceai1234567890!

# Optional: Enable Gemini Vision for OCR
ENABLE_GEMINI_VISION_OCR=true
```

---

## 🚀 Quick Start Guide

### 1. Start the Database Container

```powershell
docker compose -f docker/docker-compose.yml up -d db
```

> Binds to host port `5435` to avoid conflicts with any local PostgreSQL instance.

### 2. Install Python Dependencies

```powershell
pip install -r backend/requirements.txt
```

### 3. Create Tables & Seed Demo Data

```powershell
python -m backend.app.seed
```

> [!NOTE]
> **Test Accounts Created:**
> - **Doctor Desk:** `doctor@hospital.com` / `Password123` (Cardiology)
> - **Reception Desk:** `reception@hospital.com` / `Password123`
> - **Admin Desk:** `admin@hospital.com` / `Password123`

### 4. Verify Data Isolation (Recommended)

```powershell
python -m unittest backend.tests.test_isolation
```

### 5. Launch Backend API

```powershell
uvicorn backend.app.main:app --reload --port 8000
```

Swagger docs: [http://localhost:8000/docs](http://localhost:8000/docs)

### 6. Launch Frontend

```powershell
cd frontend && npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

### 7. (Optional) Launch GPU Speech Engine

```powershell
# Requires NVIDIA GPU + nvidia-container-toolkit
docker compose -f docker/docker-compose.yml up --build speech
```

---

## 🎛️ Feature Walkthrough

### 🎙️ Voice Registration & Reception Portal

- **OCR-driven patient registration** — upload a government ID or old hospital form; OCR extracts fields (name, DOB, phone, address), creates a `PatientRegistrationDraft`, and surfaces discrepancies for human review before confirming.
- **Profile Discrepancy Review** — if OCR-detected fields differ from existing records, they surface as reviewable `ProfileDiscrepancy` records that a doctor must approve or reject.

### 📄 Medical Record Upload & OCR Pipeline

3-tier OCR with automatic fallback:

1. **Gemini Vision** — highest accuracy, handles handwriting, tables, multilingual text
2. **PaddleOCR** — GPU-accelerated, excellent for printed documents
3. **EasyOCR** — CPU fallback for any environment

Parsed text is chunked, embedded, and written to the patient's **isolated ChromaDB collection** and their **Timeline**.

### 🕰️ Patient Timeline & RAG

Every clinical event (registration, visit, upload, prescription) is appended to a `Timeline`. The AI Clinical Agent semantically searches these events using ChromaDB vector similarity — responses are always scoped to the active patient's collection.

### 📝 AI Medical Scribe & Voice Dictation

Two speech paths:

| Mode | Description |
|---|---|
| **Cloud STT** | Groq `whisper-large-v3-turbo` → Gemini Flash fallback. Single audio chunk. Ideal for normal consultations. |
| **GPU Speech Engine** | Streaming WebSocket pipeline with Silero VAD, DeepFilterNet3 noise suppression, ECAPA-TDNN speaker verification, Faster-Whisper large-v3, and Qwen2.5-3B medical LLM corrector. Built for continuous dictation in noisy ICU/OT environments. |

The scribe parses dictated text → extracts structured SOAP notes → pre-fills prescription fields → corrects medicine names against a 4,000+ drug dictionary using `rapidfuzz`.

### 🖨️ Printable PDF Prescription Builder

ReportLab-generated A4 prescriptions include:
- Doctor credentials + hospital header
- Patient demographics, blood group, allergies
- Medication grid (S.No · Name · Strength · Frequency · Duration · Instructions)
- Native QR code (linked to Visit ID for authenticity verification)
- Doctor signature block

---

## 🧬 Speech Engine Deep Dive

The `backend/speech/` module is an independent, GPU-accelerated microservice running on port `8001` and communicating via WebSocket audio streaming.

### VRAM Budget (RTX 3060 12 GB)

| Model | VRAM |
|---|---|
| Faster-Whisper large-v3 (FP16) | ~3.0 GB |
| ECAPA-TDNN speaker model | ~0.5 GB |
| Qwen2.5-3B-Instruct GGUF (28 layers) | ~2.5 GB |
| CUDA runtime + fragmentation | ~1.5 GB |
| **Total allocated** | **~7.5 GB** |
| **Headroom for concurrent sessions** | **~4.5 GB** |

### Startup Sequence (order matters for OOM prevention)

```
[1] SQLite speech DB init
[2] Silero VAD            (CPU, negligible VRAM)
[3] DeepFilterNet3        (CPU, preserves VRAM for Whisper)
[4] ECAPA-TDNN speaker    (CUDA Stream 1, ~0.5 GB)
[5] Faster-Whisper        (CUDA Stream 0, ~3.0 GB — largest, loaded last)
[6] Qwen2.5-3B LLM        (GPU partial offload, ~2.5 GB)
```

### Pipeline Per Audio Chunk

```
Microphone -> VAD gate -> Noise suppression -> Wake word check
-> Speaker verification -> Whisper transcription -> Confidence gate
-> Medical LLM correction -> Medicine fuzzy validator -> Final text
-> WebSocket SSE to frontend
```

### Key Config Parameters (`config/speech_config.yaml`)

| Parameter | Default | Purpose |
|---|---|---|
| `VAD_MERGE_PAUSE_MS` | 800 ms | Merges brief pauses so "500mg... twice daily" is not split into two segments |
| `CONFIDENCE_LOW_THRESHOLD` | 0.70 | Re-decodes with BEAM_SIZE_HIGH=10 below this score |
| `CONFIDENCE_REJECT_THRESHOLD` | 0.40 | Discards chunk entirely below this score |
| `SPEAKER_DEFAULT_THRESHOLD` | 0.75 | ECAPA-TDNN cosine similarity cutoff per doctor |
| `DYNAMIC_VOCAB_MAX_PER_DOCTOR` | 200 | Per-doctor custom vocabulary injected as Whisper prompt |
| `WAKE_WORDS_START` | "hello doctor", "begin consultation" | Activates recording |
| `WAKE_WORDS_STOP` | "generate prescription", "end consultation" | Stops and triggers prescription generation |

---

## 🤖 AI Clinical Agent (ClinicalAgent)

The `ClinicalAgent` in `backend/app/services/agent.py` is a multi-turn tool-calling agent built on **native Gemini function calling** (not text-parsed ReAct). It is the most safety-critical component of the system.

### Safety Architecture

| Safety Mechanism | Implementation |
|---|---|
| **Patient ID binding** | `patient_id` is bound server-side at tool execution — the LLM never controls which patient is queried |
| **Per-tool call cap** | `MAX_CALLS_PER_TOOL = 2` prevents a confused agent from looping the same tool |
| **Wall-clock timeout** | `TIMEOUT_SECS = 28` with graceful partial-answer fallback |
| **Missing allergy data** | `check_drug_allergy` explicitly flags when the allergy list is empty — absence of data is never treated as "no allergy" |
| **Grounded vs ungrounded labeling** | Responses from `general_medical_knowledge` are prefixed with *(General medical knowledge — not derived from this patient's records)* |
| **Safety disclaimer** | Drug safety answers always append a clinical verification reminder |
| **Full audit trail** | Every agent run is persisted to `AuditLog` with tools used and answer preview |

### Available Tools

| Tool | Data Source | Safety Flag |
|---|---|---|
| `search_patient_history` | ChromaDB RAG (patient-isolated) | Grounded |
| `get_patient_profile` | PostgreSQL Patient table | Grounded |
| `get_recent_prescriptions` | PostgreSQL Prescription table | Grounded |
| `check_drug_allergy` | Patient allergy list + cross-reactivity map | Grounded + Safety |
| `get_visit_timeline` | PostgreSQL Timeline table | Grounded |
| `general_medical_knowledge` | LLM general knowledge only | Ungrounded + Disclaimer |

---

## 💡 My POV: Gaps & Strengths as a Prototype

> An honest technical assessment from the perspective of converting this into a real, deployable hospital product.

### ✅ What Is Done Right

**Patient data isolation is genuinely solid.** Deterministic ChromaDB collection namespaces per patient, combined with server-side `patient_id` binding in the agent, is a production-grade design pattern. Most demos skip this entirely.

**The speech pipeline is architecturally serious.** Running DeepFilterNet on CPU to preserve VRAM for Whisper, the VRAM budget table, and the model startup ordering demonstrate real deployment thinking — not just "call Whisper API and pray."

**Safety disclaimers in the agent are present and correct.** The missing-allergy-data flag is a clinical necessity. "No data does not mean no allergy" is not obvious and it's handled explicitly.

**3-tier OCR fallback is pragmatic.** Real hospital documents range from pristine PDFs to 30-year-old photocopied forms. The Gemini Vision → PaddleOCR → EasyOCR chain handles this spectrum.

**AES-256 field-level encryption** is the right choice over whole-disk encryption alone. A raw DB dump is useless without the key — this matters when regulators ask about breach impact.

**Dynamic API key management** with fail-count tracking and DB-backed rotation is production-thinking, not a prototype shortcut.

### ⚠️ Prototype Gaps (Honest Assessment)

| Gap | Current State | Why It Matters |
|---|---|---|
| **No HL7 FHIR integration** | Custom JSON schemas | Every real hospital runs an HIS. Without FHIR R4, this system is an island that no IT department will integrate. |
| **Single-node architecture** | One FastAPI process | Hospitals run 24/7. No load balancer, no horizontal scaling, no failover. |
| **No audit log viewer UI** | Logs written to DB but no query interface | Regulators require searchable access logs. |
| **Notifications are simulated** | Generated from first 3 patients in the list | Real system needs WebSocket push or SSE-based event delivery. |
| **No multi-tenancy** | All doctors share one DB schema | SaaS deployment requires hospital-level tenant isolation. |
| **No offline agent fallback** | Agent/OCR requires cloud APIs | In a real ICU, internet can drop. Local STT works; agent does not. |
| **PDF prescriptions not digitally signed** | QR code links to Visit ID only | PKCS#7 digital signatures are required for legal e-prescription validity. |
| **No patient consent management** | Patients cannot view/revoke their data | HIPAA and DPDP Act 2023 require this. |
| **Static medicine dictionary** | `medicines.json` loaded at startup | Formularies change. Needs a live drug database connection. |
| **No drug-drug interaction (DDI) checks** | Only allergy cross-check exists | Age-based dosing, renal adjustment, and DDI checks are absent. |

---

## 🚀 Road to a Real Hospital Product

> A structured, opinionated roadmap to convert MetroVoice AI into a production-grade hospital deployment.

---

### Phase 1 — Compliance & Legal Foundation *(Do this before anything else)*

**1.1 — HIPAA / DPDP Compliance Hardening**
- Replace the `.env` `ENCRYPTION_KEY` default with a cloud KMS-managed key (AWS KMS / Google Cloud KMS / Azure Key Vault). The current Fernet key is a prototype shortcut.
- Add **data retention policies** — define auto-deletion schedules for audit logs and temporary OCR files.
- Implement **patient consent management** — patients must be able to view stored data, request corrections, and revoke consent.
- Conduct a formal **HIPAA Security Risk Assessment** before any pilot.

**1.2 — Legal Prescription Validity**
- Integrate **PKI digital signatures** (PKCS#7 / CAdES) into the ReportLab PDF builder. A QR code is a verification convenience, not a legal signature.
- Confirm e-prescription compliance requirements per jurisdiction (India: NMC e-prescription guidelines; US: DEA EPCS for controlled substances).

**1.3 — Audit Log UI**
- Build an admin-facing audit log viewer to answer: *"Who accessed Patient X between Date A and Date B?"*
- The `AuditLog` table schema is already correct — only the UI and query endpoints are missing.

---

### Phase 2 — EHR Integration *(The most critical technical milestone)*

**2.1 — HL7 FHIR R4 Adapter**

Map current PostgreSQL models to FHIR Resources:

| Current Model | FHIR Resource |
|---|---|
| `Patient` | `FHIR Patient` |
| `Visit` | `FHIR Encounter` |
| `Prescription` | `FHIR MedicationRequest` |
| `MedicalRecord` | `FHIR DocumentReference` |

Use the `fhir.resources` Python library for schema validation. This unlocks integration with Cerner, Epic, and Bahmni (common in India).

**2.2 — Bidirectional HIS Sync**
- Implement a **FHIR Subscription** listener so that when a patient is admitted in the HIS, they automatically appear in MetroVoice's queue — no manual re-entry.

**2.3 — Live Formulary API**
- Replace `medicines.json` with a live connection to the hospital formulary or a national drug API (India: CDSCO database; US: FDA NDC API). This enables real-time availability checks and pricing.

---

### Phase 3 — Clinical Safety Upgrades *(Non-negotiable for doctor trust)*

**3.1 — Drug-Drug Interaction (DDI) Engine**
- The current `check_drug_allergy` only checks allergies. Real safety requires **DDI checking** against the patient's active medication list.
- Integrate with OpenFDA / RxNorm (open) or First Databank / Micromedex (licensed clinical decision support).

**3.2 — Dosage Validation**
- Add age-appropriate dosing checks (pediatric dosing is categorically different).
- Add renal/hepatic function adjustments using the patient's latest lab results pulled from FHIR.

**3.3 — Real-Time Critical Alert System**
- WebSocket push to the doctor's dashboard for:
  - Critical lab values (e.g., K+ > 6.5 mEq/L)
  - DDI detected in a new prescription
  - Patient waiting over threshold time
- Replace the simulated notification system in `DashboardLayout.tsx`.

---

### Phase 4 — Scalability & Reliability *(For multi-department rollout)*

**4.1 — Multi-Tenancy**
- Add `hospital_id` foreign key to every table.
- Use PostgreSQL schema-per-tenant for hard data isolation.
- ChromaDB collections: `hospital_{id}_patient_{id}_collection`.

**4.2 — Horizontal API Scaling**

```
              Load Balancer (Nginx / Traefik)
                        |
         +--------------+--------------+
         |              |              |
   FastAPI Pod 1  FastAPI Pod 2  FastAPI Pod 3
         |              |              |
         +--------------+--------------+
                        |
               PostgreSQL Primary
               + Read Replica(s)
                        |
              Redis (session + agent cache)
```

- Move ChromaDB to Qdrant Cloud or Weaviate for horizontal vector scaling.
- Use Redis for session caching and rolling agent context.

**4.3 — Offline-First Agent Mode**
- The local GPU speech engine already handles offline STT. Extend the ClinicalAgent with a **degraded offline mode** using only locally cached patient data and the local Qwen LLM.

**4.4 — Speech Engine Scaling**
- 10-doctor clinic: one RTX 3060 handles ~4-6 concurrent sessions.
- 50-doctor hospital: A100 80GB handles ~20+ concurrent sessions.
- 100+ doctors: multiple GPU nodes behind a WebSocket load balancer.

---

### Phase 5 — UX & Adoption *(Doctors will not use what frustrates them)*

**5.1 — Mobile Companion App**
- React Native / Flutter app for doctors to review prescriptions, approve discrepancies, and receive critical alerts on their phone.

**5.2 — Voice-First UX Refinements**
- **Confidence visualization** — color-coded captions showing uncertain words (doctor can tap to correct).
- **Voice correction shortcut** — doctor says *"Correction: change Amoxicillin to Azithromycin"* and the system finds and replaces in the live transcript.
- **Multilingual dictation** — Whisper supports Hindi, Tamil, Telugu dictation with English output. Wake words and post-processors need extending for Indian hospital rollout.

**5.3 — Prescription Workflow Completion**
- **Pharmacist portal** — pharmacist scans the QR code to see the original digital prescription before dispensing, reducing counterfeit risk.
- **SMS / WhatsApp delivery** — send the prescription PDF directly to the patient's phone after doctor approval.

---

### Phase 6 — Commercialization

**6.1 — Deployment Models**

| Model | Target Customer | Notes |
|---|---|---|
| **On-premise** | Large government hospitals, teaching hospitals | Installed on hospital's own GPU server. No data leaves the building. Premium tier. |
| **Private cloud** | Mid-size private hospital chains | Deployed on hospital's cloud VPC. Managed by your team. |
| **SaaS** | Small clinics, single-doctor practices | Multi-tenant cloud deployment. Lowest cost. Strictest data isolation required. |

**6.2 — Revenue Model**
- **Per-seat licensing** — per doctor per month (SaaS)
- **Per-consultation billing** — micro-billing for small clinics
- **Hardware bundle** — pre-configured GPU workstation + software for offline-first hospitals
- **Integration fee** — one-time HIS/FHIR integration setup per hospital

**6.3 — Regulatory Milestones (India-first)**
- Register as **Software as Medical Device (SaMD)** under CDSCO
- Obtain **MDR 2017 compliance** for the prescription generation module
- Comply with **DPDP Act 2023** for all PHI processing
- For US: **FDA SaMD pre-submission** + **HIPAA Business Associate Agreement** with each hospital customer

---

### Summary Roadmap

```
Now (Prototype) ─────────────────────────────────────────────────────► Production
      │                                                                      │
      ▼                                                                      ▼
 Phase 1          Phase 2          Phase 3          Phase 4          Phase 5/6
Compliance        EHR/FHIR        Clinical         Scaling          Commercial
& Legal           Integration     Safety           & Reliability    Launch
(3 months)        (3-6 months)    Upgrades         (6-9 months)     (12+ months)
                                  (2-3 months)
```

> **The single biggest unlock:** HL7 FHIR integration (Phase 2). Without it, the system cannot communicate with existing hospital IT infrastructure, and adoption will be near-zero regardless of how good the AI features are. Run Phase 1 and Phase 2 in parallel.

---

## 🙌 Credits & Acknowledgements

Built as a working prototype demonstrating production-grade patterns for AI-assisted clinical workflows. The system is not FDA/CDSCO cleared and is intended for research and demonstration purposes only.

> **Clinical Disclaimer:** This system is a prototype. All AI-generated prescriptions, drug-safety checks, and clinical recommendations must be reviewed and confirmed by a licensed physician before use in any real clinical setting.
