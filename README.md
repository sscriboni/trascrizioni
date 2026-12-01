# 🎙️ Studio Trascrizioni & Analisi Gemini

Applicazione web basata su **Streamlit** per trascrivere registrazioni audio e video (anche di lunga durata o suddivise in più parti), produrre una **Trascrizione Fluida**, generare un documento **Rielaborato** personalizzabile con **Google Gemini** e sintetizzare una versione **Audio Parlato (TTS)** in italiano.

---

## ✨ Funzionalità Principali

### 1. Sorgenti Audio/Video & Gestione Multi-Lezione
- **Cartella locale `audio/` (modalità Batch):** rileva automaticamente i file multimediali (`.mp3`, `.mp4`, `.wav`, `.m4a`, `.ogg`, `.aac`, `.wma`, `.flac`, `.webm`, `.mkv`) e permette di comporre più lezioni in un unico lotto, assegnando argomento, data e ora.
- **Drag & Drop:** caricamento diretto di uno o più file dall'interfaccia web.
- **Link Google Drive:** download diretto da URL o ID di file Google Drive.
- **Concatenazione automatica:** se una lezione è composta da più file/parti, vengono uniti automaticamente in sequenza tramite **PyAV** prima della trascrizione.
- **Archiviazione automatica degli originali:** al termine dell'elaborazione i file della cartella `audio/` possono essere spostati automaticamente in `audio elaborati/`.

### 2. Doppio Motore di Trascrizione (ASR)
- **Cloud — Gemini Audio (Rapido):** utilizza la Gemini File API per trascrivere rapidamente registrazioni lunghe (circa 1 ora di audio in 1-2 minuti), con supporto ai modelli Gemini configurabili dalla barra laterale (`gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-2.5-flash-lite`, `gemini-3.8-flash`, `gemini-3.5-flash`, `gemini-2.5-flash`, `gemini-2.5-pro`).
- **Locale — `faster-whisper` (Offline):** trascrizione interamente locale con filtro VAD (*Voice Activity Detection*) per rimuovere i silenzi, selezione del modello (`tiny`, `base`, `small`, `medium`, `large-v3`), rilevamento automatico di GPU CUDA (`float16`) o CPU (`int8`) ed esportazione con timestamp SRT.

### 3. Trascrizione Fluida & Rielaborato AI
- **Trascrizione Fluida:** ripulisce e rende scorrevole la trascrizione grezza rispettando le regole personalizzabili dell'utente.
- **Rielaborato (opzionale):** genera un documento organico e approfondito in Markdown (es. dispensa/saggio didattico o altri stili personalizzati).
- **Profili di regole personalizzabili:** gestione di preset salvati in `rules_presets.json`, con possibilità di creare, modificare, eliminare, esportare/importare configurazioni JSON e sincronizzarle su Google Cloud Storage in ambiente Cloud Run.

### 4. Sintesi Vocale Text-to-Speech (Opzionale)
- Genera un file audio `.mp3` narrato a partire dalla trascrizione utilizzando **Microsoft Edge TTS** (`edge-tts`) con pulizia automatica di intestazioni, timestamp e formattazione Markdown.
- **Voci neurali italiane disponibili:** Diego, Elsa, Giuseppe (Multilingual), Isabella.
- **Velocità di lettura regolabile:** da `-20%` a `+30%`.

### 5. Esportazione, Archivio ZIP & Metriche
- **Salvataggio organizzato** in sottocartelle dedicate all'interno di `output/`:
  - `output/trascrizioni/` — trascrizioni fluide (`.txt`)
  - `output/rielaborati/` — documenti rielaborati (`.md`)
  - `output/audio_tts/` — file audio narrati (`.mp3`)
  - `output/zip/` — archivi completi `.zip` (opzionali) con inclusione del **PDF** del rielaborato
  - `output/log/` — log dettagliati delle operazioni
- **Monitoraggio tempi di esecuzione:** misurazione e visualizzazione del tempo impiegato per ogni singola fase (concatenazione, ASR, trascrizione fluida, rielaborato, TTS, salvataggio) e del totale.

### 6. Strumenti CLI di Utilità
- **`trascrivi.py`:** trascrizione veloce da riga di comando tramite `faster-whisper` con esportazione di `.txt`, `.srt` e audio TTS.
- **`converti_audio.py` / `converti_in_audio.bat`:** estrazione e compressione della traccia audio da file video (`.mp4`, `.mkv`, `.mov`, `.avi`, `.webm`) in `.mp3` o `.m4a` a 64 kbps (ideale per ridurre drasticamente la dimensione dei file).

---

## 📦 Modalità di Installazione

### Prerequisiti
- **Python 3.10 o superiore**
- Una chiave API di **Google AI Studio (Gemini)**, ottenibile da [Google AI Studio](https://aistudio.google.com/app/apikey) *(necessaria per Gemini Audio, Trascrizione Fluida e Rielaborato; non richiesta se usi solo `faster-whisper` da CLI)*

### 1. Clona il repository
```bash
git clone https://github.com/sscriboni/trascrizioni.git
cd trascrizioni
```

### 2. Crea e attiva un ambiente virtuale
**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**Windows (Prompt dei comandi / CMD):**
```cmd
python -m venv .venv
.venv\Scripts\activate.bat
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Installa le dipendenze
```bash
pip install -r requirements.txt
```

> **Nota GPU (opzionale):** per accelerare `faster-whisper` su GPU NVIDIA, assicurati di avere i driver CUDA aggiornati e una build di PyTorch compatibile con CUDA.

### 4. Configura la chiave API Gemini
Copia il file di esempio `.env.example` in `.env`:
```bash
cp .env.example .env
```
*(Su Windows CMD: `copy .env.example .env`)*

Apri `.env` e inserisci la tua chiave API:
```env
GEMINI_API_KEY=la_tua_api_key_qui
```
In alternativa, potrai inserire e salvare la chiave API direttamente dalla barra laterale della dashboard web.

---

## 🚀 Istruzioni per l'Utilizzo

### Avvio della Dashboard Web (Streamlit)

- **Su Windows (consigliato):** fai doppio clic su `avvia_dashboard.bat`. Lo script carica automaticamente le variabili da `.env`, attiva `.venv` (o `venv`) se presente, verifica Streamlit e avvia `app/app.py`.
- **Da terminale (Windows / macOS / Linux):**
  ```bash
  streamlit run app/app.py
  ```
  L'interfaccia si aprirà automaticamente nel browser all'indirizzo `http://localhost:8501`.

### Flusso di Lavoro nella Dashboard

1. **Configura le impostazioni (barra laterale sinistra):**
   - Verifica o inserisci la **Chiave API Google Gemini**.
   - Scegli il **Motore di Trascrizione** (*Cloud: Gemini Audio* oppure *Locale: faster-whisper*) e il **Modello Gemini**.
   - (Opzionale) Seleziona voce e velocità nella sezione **Sintesi Vocale (Text-to-Speech)**.
2. **Seleziona l'origine audio:**
   - **Cartella locale `audio/`:** copia i tuoi file audio/video nella cartella `audio/`, quindi componi una o più lezioni scegliendo i file in ordine di ascolto, l'argomento e la data/ora.
   - **Carica file (Drag & Drop):** trascina direttamente uno o più file nell'area di upload.
   - **Link Google Drive:** incolla uno o più link di condivisione Google Drive.
3. **Personalizza le regole (opzionale):**
   - Espandi la sezione delle regole per scegliere un preset di rielaborazione, modificarne le istruzioni o salvarne di nuovi.
4. **Scegli gli output da generare e avvia:**
   - **1. Trascrizione Fluida** *(attiva di default)*
   - **2. Rielaborato** *(opzionale)*
   - **3. Audio (TTS)** *(opzionale)*
   - **4. Archivio ZIP** *(opzionale, include anche il PDF del rielaborato se generato)*
   - Fai clic sul pulsante di avvio per elaborare la lezione o l'intero lotto.
5. **Consulta e scarica i risultati:**
   - Al termine puoi leggere l'anteprima della trascrizione e del rielaborato, ascoltare l'audio TTS direttamente nel browser e scaricare i singoli file o l'archivio ZIP. Tutti i file vengono salvati automaticamente in `output/`.

---

### Uso degli Strumenti da Riga di Comando

#### Trascrizione locale rapida (`app/trascrivi.py`)
```bash
python app/trascrivi.py percorso/al/file.mp3
```
Genera nella stessa cartella del file sorgente: `<nome>.txt`, `<nome>.srt` e `<nome>_audio_tts.mp3`.

#### Estrazione e compressione audio da video (`app/converti_audio.py`)
- Su Windows puoi fare doppio clic su `converti_in_audio.bat` o trascinarvi sopra un file video.
- Da terminale:
  ```bash
  python app/converti_audio.py percorso/al/video.mp4
  ```

---

## ☁️ Deploy su Google Cloud Run

Il progetto include `Dockerfile`, `deploy_cloud_run.bat` e `deploy_cloud_run.sh` per la pubblicazione su **Google Cloud Run**.  
Per tutti i dettagli consulta la guida dedicata in [`README_CLOUD_RUN.md`](README_CLOUD_RUN.md).

---

## 📁 Struttura del Progetto

```text
trascrizioni/
├── app/
│   ├── app.py                    # Interfaccia web principale Streamlit
│   ├── transcription_service.py  # Motore ASR (Gemini Audio & faster-whisper)
│   ├── gemini_service.py         # Elaborazione testi, rielaborati e gestione preset Gemini
│   ├── tts_service.py            # Sintesi vocale neurale con Microsoft Edge TTS
│   ├── audio_utils.py            # Concatenazione, split con overlap e ispezione media (PyAV)
│   ├── export_utils.py           # Salvataggio output, generazione PDF e archivi ZIP
│   ├── drive_service.py          # Download file da Google Drive
│   ├── trascrivi.py              # Script CLI per trascrizione locale veloce
│   └── converti_audio.py         # Utility CLI per estrazione/compressione audio da video
├── avvia_dashboard.bat           # Script di avvio rapido su Windows
├── converti_in_audio.bat         # Avvio rapido convertitore audio su Windows
├── rules_presets.json            # Preset salvati per trascrizione fluida e rielaborato
├── requirements.txt              # Dipendenze Python
├── .env.example                  # Template variabili d'ambiente
├── Dockerfile                    # Containerizzazione per Cloud Run
├── README.md                     # Documentazione principale
├── README_CLOUD_RUN.md           # Guida al deploy su Google Cloud Run
├── audio/                        # Cartella di input per i file da elaborare
├── audio elaborati/              # Archivio automatico dei file già elaborati
└── output/                       # Risultati organizzati (trascrizioni, rielaborati, audio_tts, zip, log)
```
