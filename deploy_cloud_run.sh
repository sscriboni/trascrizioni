#!/usr/bin/env bash
set -e

SERVICE_NAME="studio-trascrizioni"
REGION="europe-west1"
PROJECT_ID="trascrizioni-511306"

echo "========================================================"
echo "  Distribuzione su Google Cloud Run: ${SERVICE_NAME}"
echo "  Progetto: ${PROJECT_ID}"
echo "========================================================"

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
  --execution-environment gen2

echo "========================================================"
echo "  Deploy completato con successo!"
echo "========================================================"
