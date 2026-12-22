@echo off
REM Abre el panel web y el detector de MesaVision
cd /d "%~dp0"
start "Panel MesaVision" .venv\Scripts\streamlit.exe run dashboard.py
.venv\Scripts\python.exe main.py %*
