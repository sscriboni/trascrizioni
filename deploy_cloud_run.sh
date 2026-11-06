#!/usr/bin/env bash
set -e

SERVICE_NAME="studio-trascrizioni"
REGION="europe-west1"
PROJECT_ID="trascrizioni-511306"

CONFIG_BUCKET="${PROJECT_ID}-config"

echo "========================================================"
echo "  Distribuzione su Google Cloud Run: ${SERVICE_NAME}"
echo "  Progetto: ${PROJECT_ID}"
echo "  Regione:  ${REGION}"
echo "  Bucket:   ${CONFIG_BUCKET}"
echo "========================================================"

# Verifica o crea il bucket Cloud Storage per la persistenza
if ! gcloud storage buckets describe "gs://${CONFIG_BUCKET}" >/dev/null 2>&1; then
  echo "Creazione bucket Cloud Storage per la persistenza: gs://${CONFIG_BUCKET}"
  gcloud storage buckets create "gs://${CONFIG_BUCKET}" --location="${REGION}" --project="${PROJECT_ID}"
fi

gcloud run deploy "$SERVICE_NAME" \
  --project "$PROJECT_ID" \
  --source . \
  --region "$REGION" \
  --platform managed \
  --allow-unauthenticated \
  --memory 4Gi \
  --cpu 2 \
  --timeout 3600 \
  --session-affinity \
  --execution-environment gen2 \
  --update-env-vars "GCS_CONFIG_BUCKET=${CONFIG_BUCKET}"

echo "========================================================"
echo "  Deploy completato con successo!"
echo "========================================================"
