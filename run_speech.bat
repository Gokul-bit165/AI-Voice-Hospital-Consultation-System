@echo off
echo Starting Local Speech Engine (Whisper) on port 8001...
if exist "C:\Users\Admin\anaconda3\envs\neha\python.exe" (
    C:\Users\Admin\anaconda3\envs\neha\python.exe -m uvicorn backend.speech_main:app --host 0.0.0.0 --port 8001
) else (
    python -m uvicorn backend.speech_main:app --host 0.0.0.0 --port 8001
)
pause
