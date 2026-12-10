@echo off
setlocal
cd /d "%~dp0"

echo Starting Resume Engine at http://127.0.0.1:8000 ...
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8000"
uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
