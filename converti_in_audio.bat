@echo off
setlocal
cd /d "%~dp0"

echo ========================================================
echo   Convertitore MP4 in MP3 (per Google Cloud Run)
echo ========================================================

python app/converti_audio.py %1

pause
