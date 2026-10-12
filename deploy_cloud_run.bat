@echo off
setlocal

:: Assicura che la directory di lavoro sia la cartella del progetto
cd /d "%~dp0"

echo ========================================================
echo   Distribuzione su Google Cloud Run
echo ========================================================

:: Imposta il nome del servizio, il progetto e la regione
set PROJECT_ID=trascrizioni-511306
set SERVICE_NAME=studio-trascrizioni
set REGION=europe-west1

echo Progetto: %PROJECT_ID%
echo Servizio: %SERVICE_NAME%
echo Regione:  %REGION%
echo Cartella: %CD%
echo.

:: Esegui il build e il deploy direttamente con gcloud
gcloud run deploy %SERVICE_NAME% ^
  --project %PROJECT_ID% ^
  --source . ^
  --region %REGION% ^
  --platform managed ^
  --allow-unauthenticated ^
  --memory 4Gi ^
  --cpu 2 ^
  --timeout 3600 ^
  --session-affinity ^
  --execution-environment gen2

if %ERRORLEVEL% EQU 0 (
    echo.
    echo ========================================================
    echo   Deploy completato con successo!
    echo ========================================================
) else (
    echo.
    echo   Errore durante il deploy. Verifica di aver installato la Google Cloud CLI e fatto il login:
    echo   gcloud auth login
    echo   gcloud config set project TUO_PROJECT_ID
)

pause
