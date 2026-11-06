@echo off
setlocal

:: Assicura che la directory di lavoro sia la cartella del progetto
cd /d "%~dp0"

echo ========================================================
echo   Distribuzione su Google Cloud Run
echo ========================================================

:: Imposta il nome del servizio, il progetto, la regione e il bucket di configurazione
set PROJECT_ID=trascrizioni-511306
set SERVICE_NAME=studio-trascrizioni
set REGION=europe-west1
set CONFIG_BUCKET=%PROJECT_ID%-config

echo Progetto: %PROJECT_ID%
echo Servizio: %SERVICE_NAME%
echo Regione:  %REGION%
echo Bucket:   %CONFIG_BUCKET%
echo Cartella: %CD%
echo.

:: Verifica / Creazione bucket per la persistenza delle regole
call gcloud storage buckets describe gs://%CONFIG_BUCKET% >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo Creazione bucket Cloud Storage per la persistenza: gs://%CONFIG_BUCKET%
    call gcloud storage buckets create gs://%CONFIG_BUCKET% --location=%REGION% --project=%PROJECT_ID%
)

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
  --execution-environment gen2 ^
  --update-env-vars GCS_CONFIG_BUCKET=%CONFIG_BUCKET%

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
