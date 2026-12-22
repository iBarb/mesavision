@echo off
REM Abre MesaVision con el panel web (http://localhost:8000)
REM Ejemplo con el video de CCTV:  iniciar_web.bat --fuente videos\cctv_restaurante.mp4 --mesas mesas_cctv.json
cd /d "%~dp0"
start "" http://localhost:8000
.venv\Scripts\python.exe servidor.py %*
