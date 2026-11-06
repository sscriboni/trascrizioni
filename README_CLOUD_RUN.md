# Guida alla Pubblicazione su Google Cloud Run

Questa guida spiega come pubblicare l'applicazione **Studio Trascrizioni** su Google Cloud Run.

---

## 📋 Prerequisiti

1. Un account **Google Cloud** con fatturazione abilitata.
2. La **Google Cloud CLI (`gcloud`)** installata sul computer ([Scarica da qui](https://cloud.google.com/sdk/docs/install)).
3. Un progetto Google Cloud attivo.

---

## 🚀 Pubblicazione Rapida (Consigliata)

Grazie al comando `gcloud run deploy --source .`, Google Cloud costruisce l'immagine Docker automaticamente nel cloud tramite **Cloud Build** e la distribuisce su Cloud Run, senza bisogno di avere Docker installato sul tuo computer locale!

### 1. Login e selezione progetto
Apri il terminale (PowerShell o Prompt dei comandi) nella cartella del progetto:

```bash
gcloud auth login
gcloud config set project ID_DEL_TUO_PROGETTO
```

### 2. Abilitazione delle API necessarie (solo la prima volta)
```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com
```

### 3. Deploy dell'applicazione

Puoi fare doppio clic su [`deploy_cloud_run.bat`](file:///g:/Il%20mio%20Drive/Progetti/trascrizioni/deploy_cloud_run.bat) oppure lanciare questo comando:

```bash
gcloud run deploy studio-trascrizioni \
  --source . \
  --region europe-west1 \
  --platform managed \
  --allow-unauthenticated \
  --memory 4Gi \
  --cpu 2 \
  --timeout 3600 \
  --session-affinity \
  --execution-environment gen2
```

*(Se vuoi proteggere l'app con l'autenticazione Google Cloud IAM, ometti `--allow-unauthenticated`).*

---

## 🔑 Configurazione della Chiave Gemini API

Hai due modi per passare la chiave di Google Gemini:

### Opzione A: Come variabile d'ambiente al deploy (Consigliata)
Aggiungi il parametro `--set-env-vars` al comando di deploy:
```bash
gcloud run deploy studio-trascrizioni \
  --source . \
  --region europe-west1 \
  --set-env-vars GEMINI_API_KEY="LA_TUA_CHIAVE_API" \
  ...
```

### Opzione B: Direttamente dall'interfaccia Web
Puoi inserire la chiave API direttamente nella barra laterale dell'applicazione Streamlit una volta aperta nel browser.

---

## 💾 Persistenza dei Parametri e Profili di Rielaborazione

Per evitare la perdita delle personalizzazioni alle regole e ai profili di rielaborazione ad ogni aggiornamento o spegnimento del container:

1. **Sincronizzazione automatica su Google Cloud Storage:**
   Gli script di deploy (`deploy_cloud_run.bat` e `deploy_cloud_run.sh`) creano e collegano automaticamente un bucket GCS dedicato (`trascrizioni-511306-config`) impostando la variabile d'ambiente `GCS_CONFIG_BUCKET`.
   Ogni volta che salvi o modifichi un profilo dall'interfaccia web, il file `rules_presets.json` viene salvato direttamente nel bucket Cloud Storage, rimanendo intatto ad ogni successivo deploy o riavvio.

2. **Esportazione & Importazione JSON dalla Dashboard:**
   Nel tab **"⚙️ Regole di Trascrizione & Rielaborato" > "💾 Backup & Persistenza Cloud"** puoi:
   - Scaricare in qualsiasi momento il backup di `rules_presets.json` sul tuo computer con il pulsante **"📥 Scarica rules_presets.json"**.
   - Caricare e applicare un file di regole precedentemente salvato con **"📤 Importa Configurazione"**.

---

## ⚙️ Spiegazione dei Parametri Cloud Run

* `--memory 4Gi`: Fornisce 4 GB di RAM, necessari per il caricamento dei modelli Whisper e la manipolazione di file audio/video lunghi.
* `--cpu 2`: Alloca 2 vCPU per velocizzare la decodifica audio e l'inferenza CPU.
* `--timeout 3600`: Aumenta il timeout massimo a 60 minuti (il default di Cloud Run è 5 minuti), fondamentale per trascrivere file multimediali lunghi.
* `--session-affinity`: Mantiene le connessioni WebSocket di Streamlit legate alla stessa istanza, evitando disconnessioni accidentali durante l'elaborazione.
* `--execution-environment gen2`: Usa la seconda generazione dell'ambiente Cloud Run per migliori prestazioni di I/O e compatibilità Linux.
