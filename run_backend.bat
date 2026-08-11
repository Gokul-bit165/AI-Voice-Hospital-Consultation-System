@echo off
echo Starting Backend FastAPI server...
if exist "C:\Users\Admin\anaconda3\envs\neha\python.exe" (
    C:\Users\Admin\anaconda3\envs\neha\python.exe -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
) else (
    python -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
)
pause
