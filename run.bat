@echo off
title Warehouse API server
cd /d "%~dp0"
call .venv\Scripts\activate.bat
rem Open Swagger in the browser 3 seconds later, when the server is up
start "" cmd /c "timeout /t 3 >/dev/null & start http://127.0.0.1:8000/docs"
uvicorn app.main:app --reload
pause
