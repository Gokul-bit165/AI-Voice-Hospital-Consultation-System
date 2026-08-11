# 🏥 MetroVoice AI — Setup & Run Guide

Step-by-step instructions to get the project running after cloning.

---

## Prerequisites

Make sure you have the following installed:

| Tool | Purpose |
|---|---|
| [Conda](https://docs.conda.io/en/latest/) | Python environment manager |
| [Node.js ≥ 18](https://nodejs.org/) | Frontend runtime |
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) | PostgreSQL database |
| [Git](https://git-scm.com/) | Clone the repo |

---

## 1. Clone the Repository

```bash
git clone https://github.com/Gokul-bit165/AI-Voice-Hospital-Consultation-System.git
cd AI-Voice-Hospital-Consultation-System
```

---

## 2. Activate the Conda Environment

```bash
conda activate ai
```

> **Note:** If the `ai` environment doesn't exist yet, create it first:
> ```bash
> conda create -n ai python=3.11 -y
> conda activate ai
> ```

---

## 3. Install Backend Dependencies

```bash
pip install -r backend/requirements.txt
```

---

## 4. Configure Environment Variables

Copy the example env file and fill in your API keys:

```bash
# Windows
copy backend\.env.example backend\.env

# Mac/Linux
cp backend/.env.example backend/.env
```

Then open `backend/.env` and fill in the required values:

| Variable | How to Get |
|---|---|
| `GEMINI_API_KEY` | [aistudio.google.com](https://aistudio.google.com/app/apikey) (free) |
| `GROQ_API_KEY` | [console.groq.com](https://console.groq.com/) (free) |
| `ENCRYPTION_KEY` | Run: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `JWT_SECRET_KEY` | Run: `python -c "import secrets; print(secrets.token_hex(32))"` |

---

## 5. Start the Database (Docker)

```bash
docker compose -f docker/docker-compose.yml up db -d
```

This starts **PostgreSQL** on port `5435`. Wait a few seconds for it to be ready.

---

## 6. Start the Backend (FastAPI)

Open a terminal, activate conda, then run from the **project root**:

```bash
conda activate ai
python -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

Or use the provided batch script (Windows only):

```bash
run_backend.bat
```

✅ Backend will be available at: `http://localhost:8000`
📖 API docs at: `http://localhost:8000/docs`

---

## 7. Start the Frontend (Next.js)

Open a **new terminal** and run:

```bash
cd frontend
npm install        # only needed on first run
npm run dev
```

✅ Frontend will be available at: `http://localhost:3000`

Or use the provided batch script (Windows only):

```bash
run_frontend.bat
```

---

## 8. (Optional) Speech Engine with GPU

If you have an NVIDIA GPU and want to run the local Whisper speech engine:

```bash
docker compose -f docker/docker-compose.yml up --build
```

> ⚠️ This requires the NVIDIA Container Toolkit and downloads large models (~3–5 GB) on first run.

---

## Quick Reference — All Services

| Service | URL | How to Start |
|---|---|---|
| Backend API | `http://localhost:8000` | `python -m uvicorn backend.app.main:app --reload` |
| API Docs (Swagger) | `http://localhost:8000/docs` | *(auto, with backend)* |
| Frontend | `http://localhost:3000` | `cd frontend && npm run dev` |
| PostgreSQL | `localhost:5435` | `docker compose -f docker/docker-compose.yml up db -d` |
| Speech Engine | `http://localhost:8001` | `docker compose -f docker/docker-compose.yml up --build` |

---

## Typical Startup Order

```
1. conda activate ai
2. docker compose -f docker/docker-compose.yml up db -d    <- PostgreSQL
3. python -m uvicorn backend.app.main:app --reload         <- Backend  (new terminal, conda activated)
4. cd frontend && npm run dev                               <- Frontend (new terminal)
```

---

## Troubleshooting

**`ModuleNotFoundError`** — Make sure your conda `ai` environment is activated and you ran `pip install -r backend/requirements.txt`.

**`Connection refused` on port 5435** — Docker is not running or the DB container hasn't started. Run `docker ps` to check.

**`ENCRYPTION_KEY` error** — You haven't filled in `backend/.env`. Follow Step 4.

**Frontend `npm install` fails** — Make sure Node.js >= 18 is installed (`node -v`).
