@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Studio Trascrizioni ^& Analisi Gemini

echo ========================================================
echo   Avvio della Dashboard Streamlit
echo ========================================================

REM 1. Carica le variabili dal file .env (se presente)
if exist ".env" (
    echo Caricamento variabili da .env...
    for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
        if not "%%~A"=="" set "%%~A=%%~B"
    )
)

REM 2. Attiva il virtual environment locale se presente (.venv o venv)
set "PYTHON_CMD=python"
if exist ".venv\Scripts\activate.bat" (
    echo Attivazione virtual environment ^(.venv^)...
    call ".venv\Scripts\activate.bat"
) else if exist "venv\Scripts\activate.bat" (
    echo Attivazione virtual environment ^(venv^)...
    call "venv\Scripts\activate.bat"
) else (
    python -c "import sys" >nul 2>&1
    if errorlevel 1 (
        py -c "import sys" >nul 2>&1
        if not errorlevel 1 set "PYTHON_CMD=py"
    )
)

REM 3. Verifica che Streamlit sia disponibile e avvia la dashboard
%PYTHON_CMD% -m streamlit --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERRORE] Streamlit non trovato nell'ambiente Python attivo ^(%PYTHON_CMD%^).
    echo Esegui: %PYTHON_CMD% -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

echo Avvio di app/app.py con %PYTHON_CMD%...
%PYTHON_CMD% -m streamlit run app/app.py

if errorlevel 1 (
    echo.
    echo [ERRORE] La dashboard si e' chiusa con un errore.
    pause
)
