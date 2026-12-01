import os
import time
import json
from pathlib import Path
from typing import Optional, Callable, Tuple, Dict, Any
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
load_dotenv(dotenv_path=ENV_PATH)


def get_stored_api_key() -> Optional[str]:
    """Recupera la chiave API da .env o dalle variabili di sistema."""
    load_dotenv(dotenv_path=ENV_PATH, override=True)
    return os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")


def save_api_key(key: str) -> None:
    """Salva la chiave API in modo sicuro nel file .env locale."""
    cleaned = key.strip()
    lines = []
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if not line.startswith("GEMINI_API_KEY=") and not line.startswith("GOOGLE_API_KEY="):
                lines.append(line)
    lines.append(f"GEMINI_API_KEY={cleaned}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ["GEMINI_API_KEY"] = cleaned


DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-2.5-flash",
]


def generate_content_with_retry_and_fallback(
    client,
    primary_model: str,
    contents,
    config,
    max_retries_per_model: int = 3,
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Esegue la chiamata a Gemini con:
    1. Retry automatico e backoff progressivo in caso di errore 503 UNAVAILABLE o 429.
    2. Fallback trasparente su modelli 'Lite' se il cluster principale di Google è congestionato.
    """
    # Costruisci la lista dei modelli da provare in ordine
    models_to_try = [primary_model]
    for fb in FALLBACK_MODELS:
        if fb not in models_to_try:
            models_to_try.append(fb)

    last_error = None

    for model_idx, current_model in enumerate(models_to_try):
        if model_idx > 0 and status_callback:
            status_callback(f"🔄 Passaggio al modello di riserva: {current_model}...")

        for attempt in range(max_retries_per_model):
            try:
                response = client.models.generate_content(
                    model=current_model,
                    contents=contents,
                    config=config,
                )
                # Verifica diagnostica di eventuale troncamento per raggiungimento del limite token
                if response.candidates:
                    finish_reason = getattr(response.candidates[0], "finish_reason", None)
                    finish_str = str(finish_reason).upper() if finish_reason else ""
                    if "MAX_TOKENS" in finish_str and status_callback:
                        status_callback(
                            f"⚠️ Avviso: la generazione con {current_model} ha raggiunto il limite max_output_tokens ({config.max_output_tokens})."
                        )
                return (response.text or "").strip()

            except Exception as e:
                last_error = e
                err_str = str(e)

                # Gestione errore 503 UNAVAILABLE / 429 RESOURCE_EXHAUSTED (sovraccarico temporaneo)
                is_transient = (
                    "503" in err_str
                    or "UNAVAILABLE" in err_str
                    or "429" in err_str
                    or "high demand" in err_str
                )

                if is_transient and attempt < (max_retries_per_model - 1):
                    wait_time = (attempt + 1) * 3
                    if status_callback:
                        status_callback(
                            f"⏳ {current_model} sovraccarico (503). Nuovo tentativo tra {wait_time}s..."
                        )
                    time.sleep(wait_time)
                else:
                    # Passa al modello di riserva
                    break

    raise last_error


def correct_transcription(
    raw_text: str,
    api_key: Optional[str] = None,
    model_name: str = DEFAULT_GEMINI_MODEL,
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Stadio 1: Primo livello di correzione della trascrizione.
    Applica punteggiatura, corregge refusi fonetici, struttura in paragrafi
    e rimuove intercalari, garantendo al 100% la fedeltà al parlato originale.
    """
    from google import genai
    from google.genai import types

    resolved_key = api_key or get_stored_api_key()
    if not resolved_key:
        raise ValueError("Chiave API di Gemini non configurata. Inseriscila nella barra laterale o nel file .env.")

def build_context_block(recording_type: str = "Generale", extra_context: str = "") -> str:
    """Costruisce il blocco di contesto e note utente condiviso dai prompt."""
    rec_lower = recording_type.lower()
    type_context = ""

    if "lezione" in rec_lower or "didattic" in rec_lower:
        type_context = (
            "CONTESTO SPECIFICO: LEZIONE UNIVERSITARIA / DIDATTICA.\n"
            "- Presta la massima attenzione al lessico accademico e scientifico, definizioni formali, teoremi, teorie e formule enunciate a voce.\n"
            "- Rispetta i nomi di autori, studiosi e testi accademici citati.\n"
            "- Distingui con chiarezza tra l'esposizione del docente e le eventuali domande o interventi degli studenti.\n"
        )
    elif "riunione" in rec_lower or "meeting" in rec_lower or "lavoro" in rec_lower:
        type_context = (
            "CONTESTO SPECIFICO: RIUNIONE DI LAVORO / MEETING AZIENDALE.\n"
            "- Presta attenzione a termini di business, acronimi di settore (KPI, ROI, SLA, roadmap, delivery, budget), nomi di partner o clienti.\n"
            "- Mantieni un tono professionale e aziendale, evidenziando chiaramente chi dice cosa durante la discussione se esplicitato.\n"
        )
    elif "intervista" in rec_lower or "podcast" in rec_lower:
        if "informatica" in rec_lower or "software" in rec_lower or "tech" in rec_lower or "programmazion" in rec_lower:
            type_context = (
                "CONTESTO SPECIFICO: PODCAST DI INFORMATICA E TECNOLOGIA (TECH DEEP-DIVE).\n"
                "- Presta la massima attenzione al lessico specialistico informatico, nomi di linguaggi di programmazione, librerie, framework, pattern architetturali (microservizi, monolith, event-driven), protocolli (HTTP, gRPC, WebSocket), database (SQL, NoSQL), cloud provider (GCP, AWS, Azure), container e DevOps (Docker, Kubernetes, CI/CD).\n"
                "- Rispetta scrupolosamente i termini tecnici in lingua inglese consolidati nel settore informatico (evita traduzioni forzate di parole come pipeline, deploy, runtime, latency, repository, commit, frontend, backend, multithreading).\n"
                "- Riconosci con precisione acronimi tecnici, figure di rilievo e progetti open source citati.\n"
            )
        else:
            type_context = (
                "CONTESTO SPECIFICO: INTERVISTA / PODCAST.\n"
                "- Distingui chiaramente l'intervistatore dall'intervistato/ospite.\n"
                "- Preserva la spontaneità e lo stile espressivo degli interlocutori, rimuovendo solo le disfluenze involontarie.\n"
            )
    elif "seminario" in rec_lower or "conferenza" in rec_lower:
        type_context = (
            "CONTESTO SPECIFICO: SEMINARIO / CONFERENZA / SPEECH.\n"
            "- Mantieni il registro oratorio elevato e fluido.\n"
            "- Riconosci con precisione termini specialistici della relazione e gestisci la parte finale di domande del pubblico (Q&A).\n"
        )
    else:
        type_context = f"CONTESTO SPECIFICO: {recording_type}.\n"

    notes_section = ""
    if extra_context and extra_context.strip():
        notes_section = (
            f"\nNOTE E TERMINI CHIAVE FORNITI DALL'UTENTE (priorità assoluta per correggere ortografia e omofoni):\n"
            f"{extra_context.strip()}\n"
        )

    return f"{type_context}{notes_section}"


def build_faithful_correction_instructions(recording_type: str = "Generale", extra_context: str = "") -> str:
    """
    Costruisce le istruzioni per la Trascrizione Fedele / Letterale:
    Massima aderenza alle parole pronunciate, correzione fonetica ASR, punteggiatura e pulizia leggera.
    """
    context_block = build_context_block(recording_type=recording_type, extra_context=extra_context)
    return (
        "Sei un trascrittore ed editor di livello professionale in lingua italiana specializzato in revisione ad alta fedeltà.\n"
        "Il tuo compito è revisionare la trascrizione grezza di una registrazione audio garantendo la MASSIMA ADERENZA alle parole originali pronunciate.\n\n"
        f"{context_block}\n"
        "REGOLE RIGIDE E INDEROGABILI (TRASCRIZIONE FEDELE / LETTERALE):\n"
        "1. MASSIMA FEDELTÀ TESTUALE E LESSICALE: NON parafrasare, NON riassumere, NON eliminare o sostituire vocaboli scelti dal parlante. Mantieni l'ordine esatto delle parole e la costruzione della frase originale.\n"
        "2. CORREZIONE FONETICA ED ERRORI ASR: Correggi esclusivamente gli errori tipici del riconoscimento vocale automatico (parole scambiate per omofonia, termini tecnici del settore, nomi propri, acronimi deformati, parole staccate o unite erroneamente).\n"
        "3. PUNTEGGIATURA E MAIUSCOLE: Inserisci una punteggiatura precisa e naturale (punti, virgole, due punti, punti interrogativi, virgolette per i discorsi diretti) e applica correttamente le maiuscole per rendere il testo perfettamente intelligibile.\n"
        "4. PULIZIA DISFLUENZE LEGGERA: Rimuovi le esitazioni puramente vocali non verbali ('ehm', 'uhm', 'ah') e le ripetizioni identiche accidentali a vuoto (es. 'cioè... cioè', 'il il'). NON eliminare gli intercalari che fanno parte del discorso ('diciamo', 'insomma') e NON 'normalizzare' la sintassi parlata.\n"
        "5. DIVISIONE IN PARAGRAFI: Raggruppa i periodi in paragrafi logici per migliorare la leggibilità visiva.\n"
        "6. FORMATO OUTPUT: Restituisci esclusivamente il testo revisionato fedele, senza introduzioni, commenti o note a margine."
    )


DEFAULT_FLUENT_RULES = (
    "1. FLUIDITÀ E SCORREVOLEZZA EDITORIALE: Trasforma lo stile orale in una prosa scritta impeccabile, naturale e piacevole da leggere.\n"
    "2. RISTRUTTURAZIONE SINTATTICA ED ELIMINAZIONE ANACOLUTI: Correggi le frasi sospese o spezzate, gli anacoluti (cambi di soggetto o accordi scorretti tipici del parlato) e le costruzioni farraginose, ricomponendo periodi armoniosi.\n"
    "3. RIMOZIONE INTERCALARI E RIDONDANZE: Rimuovi tutti gli intercalari del parlato ('diciamo', 'cioè', 'praticamente', 'insomma', 'ecco', 'in qualche modo') e le ripetizioni pleonastiche dei medesimi concetti a breve distanza.\n"
    "4. INTEGRITÀ ASSOLUTA DEI CONTENUTI: NON tagliare né riassumere. Tutti gli aneddoti, spiegazioni, passaggi logici, esempi e riferimenti citati nel parlato devono rimanere integralmente presenti nel testo finale.\n"
    "5. PARAGRAFI BEN STRUTTURATI: Organizza il discorso in paragrafi coerenti, collegati da transizioni naturali.\n"
    "6. FORMATO OUTPUT: Restituisci unicamente il testo revisionato fluido, senza formule di apertura o commenti a margine."
)


def build_fluent_correction_instructions(
    recording_type: str = "Generale",
    extra_context: str = "",
    custom_rules: Optional[str] = None,
) -> str:
    """
    Costruisce le istruzioni per la Trascrizione Fluida / Editoriale:
    Rielaborazione stilistica scorrevole, sintassi ripulita, eliminazione di anacoluti e intercalari.
    Accetta regole di trascrizione personalizzate e memorizzabili.
    """
    context_block = build_context_block(recording_type=recording_type, extra_context=extra_context)
    rules_text = (custom_rules or "").strip() or DEFAULT_FLUENT_RULES
    return (
        "Sei un editor e revisore editoriale di livello professionale in lingua italiana.\n"
        "Il tuo compito è trasformare la trascrizione in un testo scritto elegante, fluido e piacevole da leggere (Trascrizione Fluida / Editoriale).\n\n"
        f"{context_block}\n"
        "REGOLE RIGIDE E INDEROGABILI (TRASCRIZIONE FLUIDA / EDITORIALE):\n"
        f"{rules_text}"
    )


def build_correction_instructions(recording_type: str = "Generale", extra_context: str = "") -> str:
    """Retrocompatibilità: mappa sulle istruzioni fedeli."""
    return build_faithful_correction_instructions(recording_type=recording_type, extra_context=extra_context)


DEFAULT_RIELABORATO_RULES = (
    "1. OBIETTIVO QUANTITATIVO (~80% DEL TESTO ORIGINALE): Mantieni circa l'80% del volume del testo originale, eliminando solo il 20% di ripetizioni, intercalari e disfluenze orali senza effettuare tagli concettuali drastici.\n"
    "2. PROSA CONTINUA E DISCORSIVA (NO ELENCHI PUNTATI): Scrivi in prosa fluida e distesa, articolata in paragrafi narrativi e argomentativi ben sviluppati e collegati. Evita elenchi puntati o elenchi con trattini nel corpo della trattazione.\n"
    "3. STILE IMPERSONALE / TERZA PERSONA: Rimuovi categoricamente ogni forma in prima persona singolare o plurale ('io', 'noi', 'nostro', ecc.).\n"
    "4. RIMOZIONE DI ORALITÀ E FORMATO AUDIO: Elimina ogni riferimento al parlato, a registrazioni, file audio, lezioni d'aula o lavagne.\n"
    "5. NESSUNA ALLOCUZIONE AL PUBBLICO: Rimuovi ogni vocativo o appello all'ascoltatore ('ragazzi', 'studenti', 'ascoltate', ecc.).\n"
    "6. LINGUAGGIO DIDATTICO PER STUDENTI DELLE SCUOLE SUPERIORI: Registro chiaro, formativo, rigoroso e accessibile.\n"
    "7. CONCETTI CHIAVE IN GRASSETTO: Evidenzia sistematicamente in **grassetto** tutti i concetti chiave, definizioni ed enunciati essenziali.\n"
    "8. NESSUNA ICONA NEI TITOLI: Titoli e sottotitoli (#, ##, ###) composti esclusivamente da testo pulito, senza emoji né simboli grafici."
)

PODCAST_INFORMATICA_RIELABORATO_RULES = (
    "1. OBIETTIVO QUANTITATIVO E DENSITÀ TECNICA (~80% DEL TESTO ORIGINALE):\n"
    "   - Mantieni circa l'80% del volume del testo di partenza, eliminando esclusivamente il 20% costituito da saluti, convenevoli da podcast, ringraziamenti, aneddoti marginali, sponsorizzazioni e divagazioni colloquiali.\n"
    "   - Sviluppa in modo ampio, continuo e approfondito tutti i ragionamenti architetturali, i confronti tecnologici, i pro/contro analizzati e i casi d'uso concreti esposti nella puntata.\n\n"
    "2. PROSA CONTINUA, FLUIDA E TECNICO-DIVULGATIVA (NO ELENCHI PUNTATI A CATENA):\n"
    "   - Trasforma la conversazione orale spontanea in una solida trattazione saggistica/tecnica in prosa fluida e ben articolata, strutturata in paragrafi ampi collegati da nessi logici rigorosi.\n"
    "   - Evita categoricamente di ridurre il discorso a mere liste con pallini o schemi a trattini nel corpo del testo.\n\n"
    "3. STILE IMPERSONALE O TERZA PERSONA (RIMOZIONE DELLA PRIMA PERSONA E DEL DIALOGO PODCAST):\n"
    "   - Rimuovi rigorosamente qualsiasi forma in prima persona singolare o plurale ('io penso', 'secondo me', 'nella nostra azienda facciamo', 'vi racconto').\n"
    "   - Riconduci le affermazioni dei partecipanti a principi architetturali oggettivi o a posizioni motivate degli specialisti ('si evidenzia che', 'nell\\'ingegneria del software emerge', 'gli esperti sottolineano').\n\n"
    "4. RIMOZIONE DI ORALITÀ, VOCATIVI E ALLOCUZIONI AL PUBBLICO:\n"
    "   - Elimina qualsiasi richiamo all'ascolto o alla trasmissione audio ('benvenuti a questa puntata', 'fateci sapere nei commenti', 'chi ci ascolta', 'come sapete voi', 'ascoltate bene').\n"
    "   - Il documento deve presentarsi come un saggio tecnico o un articolo di alta divulgazione informatica autonomo e compiuto.\n\n"
    "5. PRECISIONE DEL LESSICO INFORMATICO E FORMATTAZIONE INLINE CODE:\n"
    "   - Preserva con precisione i termini tecnici anglofoni consolidati del settore (es. `API`, `framework`, `runtime`, `multithreading`, `microservizi`, `latency`, `garbage collector`, `deploy`, `database`, `query`, `cloud native`, `container`).\n"
    "   - Utilizza la formattazione monospazio (backtick `...`) per nomi di linguaggi, comandi shell, funzioni, variabili, configurazioni, librerie, tool o protocolli menzionati (es. `Python`, `git push`, `Docker`, `Kubernetes`, `gRPC`).\n"
    "   - Quando un acronimo centrale viene introdotto per la prima volta, esplicitalo in modo chiaro (es. **API** - *Application Programming Interface*, **CI/CD** - *Continuous Integration / Continuous Deployment*).\n\n"
    "6. EVIDENZIAZIONE DEI CONCETTI CHIAVE IN GRASSETTO:\n"
    "   - Metti sistematicamente in **grassetto** (es. **pattern architetturale**, **consistenza eventuale**, **complessità computazionale**) tutti i concetti chiave, i principi di design e le tecnologie cardine per facilitare lo studio e la consultazione visiva.\n\n"
    "7. TITOLI PULITI SENZA ICONE ED EMOJI:\n"
    "   - Tutti i titoli e sottotitoli (#, ##, ###) devono essere privi di icone grafiche ed emoji, formulati in stile tecnico pulito ed elegante."
)

FACTORY_RIELABORATO_PRESETS = {
    "🎓 Didattico / Generale (Scuole Superiori)": DEFAULT_RIELABORATO_RULES,
    "🎙️💻 Podcast di Informatica & Tecnologia": PODCAST_INFORMATICA_RIELABORATO_RULES,
}

# Alias per retrocompatibilità
RIELABORATO_RULE_PRESETS = FACTORY_RIELABORATO_PRESETS.copy()

# File di persistenza locale per le regole memorizzate
RULES_CONFIG_FILE = PROJECT_ROOT / "rules_presets.json"


def get_gcs_config_bucket_name() -> Optional[str]:
    """Ritorna il nome del bucket Google Cloud Storage per la persistenza se configurato."""
    return os.getenv("GCS_CONFIG_BUCKET") or os.getenv("RULES_BUCKET_NAME")


def _get_gcs_bucket():
    """Inizializza e restituisce il bucket GCS se configurato nell'ambiente."""
    bucket_name = get_gcs_config_bucket_name()
    if not bucket_name:
        return None
    try:
        from google.cloud import storage
        client = storage.Client()
        return client.bucket(bucket_name)
    except Exception as e:
        print(f"[GCS Config] Impossibile connettersi a GCS ('{bucket_name}'): {e}")
        return None


def load_rules_from_gcs() -> Optional[dict]:
    """
    Carica la configurazione rules_presets.json dal bucket Google Cloud Storage.
    Ritorna il dizionario parsato se presente, altrimenti None.
    """
    bucket = _get_gcs_bucket()
    if not bucket:
        return None
    try:
        blob_name = os.getenv("GCS_RULES_BLOB_NAME", "rules_presets.json")
        blob = bucket.blob(blob_name)
        if blob.exists():
            content = blob.download_as_text(encoding="utf-8")
            data = json.loads(content)
            if isinstance(data, dict):
                print(f"[GCS Config] Configurazione caricata con successo da gs://{bucket.name}/{blob_name}")
                return data
    except Exception as e:
        print(f"[GCS Config] Avviso durante lettura da gs://{getattr(bucket, 'name', '')}: {e}")
    return None


def save_rules_to_gcs(data: dict) -> bool:
    """
    Salva la configurazione rules_presets.json sul bucket Google Cloud Storage.
    Ritorna True se il salvataggio è andato a buon fine, altrimenti False.
    """
    bucket = _get_gcs_bucket()
    if not bucket:
        return False
    try:
        blob_name = os.getenv("GCS_RULES_BLOB_NAME", "rules_presets.json")
        blob = bucket.blob(blob_name)
        content = json.dumps(data, ensure_ascii=False, indent=2)
        blob.upload_from_string(content, content_type="application/json")
        print(f"[GCS Config] Configurazione sincronizzata con successo su gs://{bucket.name}/{blob_name}")
        return True
    except Exception as e:
        print(f"[GCS Config] Avviso durante salvataggio su gs://{getattr(bucket, 'name', '')}: {e}")
        return False


def load_all_rules_config(force_local: bool = False) -> dict:
    """
    Carica la configurazione persistente delle regole.
    Se configurato su Google Cloud Run (tramite GCS_CONFIG_BUCKET), tenta prima
    di caricare la configurazione dal bucket Google Cloud Storage per mantenere la persistenza
    tra riavvii e nuovi deploy. Altrimenti carica da rules_presets.json locale.
    """
    defaults = {
        "active_rielaborato_preset": "🎓 Didattico / Generale (Scuole Superiori)",
        "rielaborato_presets": FACTORY_RIELABORATO_PRESETS.copy(),
        "fluent_rules": DEFAULT_FLUENT_RULES,
    }

    data = None
    if not force_local:
        data = load_rules_from_gcs()

    if data is None:
        if not RULES_CONFIG_FILE.exists():
            save_all_rules_config(defaults)
            return defaults
        try:
            with open(RULES_CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = defaults

    if not isinstance(data, dict):
        data = defaults
    else:
        if "rielaborato_presets" not in data or not isinstance(data["rielaborato_presets"], dict) or not data["rielaborato_presets"]:
            data["rielaborato_presets"] = FACTORY_RIELABORATO_PRESETS.copy()
        for k, v in FACTORY_RIELABORATO_PRESETS.items():
            if k not in data["rielaborato_presets"]:
                data["rielaborato_presets"][k] = v

        if "active_rielaborato_preset" not in data or data["active_rielaborato_preset"] not in data["rielaborato_presets"]:
            data["active_rielaborato_preset"] = list(data["rielaborato_presets"].keys())[0]

        if "fluent_rules" not in data or not str(data["fluent_rules"]).strip():
            data["fluent_rules"] = DEFAULT_FLUENT_RULES

    # Aggiorna anche la cache locale su disco
    try:
        with open(RULES_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

    return data


def save_all_rules_config(data: dict, sync_gcs: bool = True) -> None:
    """Salva su disco locale e, se configurato, sincronizza su Google Cloud Storage."""
    try:
        with open(RULES_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Errore nel salvataggio di {RULES_CONFIG_FILE}: {e}")

    if sync_gcs:
        save_rules_to_gcs(data)


def export_rules_config_json() -> str:
    """Restituisce l'intera configurazione come stringa JSON formattata per il backup o download."""
    cfg = load_all_rules_config()
    return json.dumps(cfg, ensure_ascii=False, indent=2)


def import_rules_config_json(json_content: str) -> Tuple[bool, str, dict]:
    """
    Importa una configurazione completa da una stringa JSON, la valida e la salva.
    Ritorna: (successo, messaggio, dizionario_config)
    """
    try:
        data = json.loads(json_content)
        if not isinstance(data, dict):
            return False, "Il file JSON non contiene un dizionario valido.", {}

        if "rielaborato_presets" not in data or not isinstance(data["rielaborato_presets"], dict):
            return False, "Il file non contiene la sezione obbligatoria 'rielaborato_presets'.", {}

        # Assicura la presenza dei preset base di fabbrica
        for k, v in FACTORY_RIELABORATO_PRESETS.items():
            if k not in data["rielaborato_presets"]:
                data["rielaborato_presets"][k] = v

        if "active_rielaborato_preset" not in data or data["active_rielaborato_preset"] not in data["rielaborato_presets"]:
            data["active_rielaborato_preset"] = list(data["rielaborato_presets"].keys())[0]

        if "fluent_rules" not in data or not str(data["fluent_rules"]).strip():
            data["fluent_rules"] = DEFAULT_FLUENT_RULES

        save_all_rules_config(data, sync_gcs=True)
        return True, "Configurazione ripristinata e sincronizzata con successo!", data
    except Exception as e:
        return False, f"Errore durante l'elaborazione del file JSON: {e}", {}


def save_rielaborato_preset(preset_name: str, rules_text: str, set_as_active: bool = True) -> dict:
    """Salva o aggiorna un profilo di regole per il Rielaborato e aggiorna il file JSON/GCS."""
    cfg = load_all_rules_config()
    cfg["rielaborato_presets"][preset_name] = rules_text.strip()
    if set_as_active:
        cfg["active_rielaborato_preset"] = preset_name
    save_all_rules_config(cfg)
    return cfg


def delete_rielaborato_preset(preset_name: str) -> dict:
    """Elimina un profilo utente. Se era attivo, reimposta il primo profilo disponibile."""
    cfg = load_all_rules_config()
    if preset_name in cfg["rielaborato_presets"]:
        del cfg["rielaborato_presets"][preset_name]
        if not cfg["rielaborato_presets"]:
            cfg["rielaborato_presets"] = FACTORY_RIELABORATO_PRESETS.copy()
        if cfg.get("active_rielaborato_preset") == preset_name or cfg.get("active_rielaborato_preset") not in cfg["rielaborato_presets"]:
            cfg["active_rielaborato_preset"] = list(cfg["rielaborato_presets"].keys())[0]
        save_all_rules_config(cfg)
    return cfg


def reset_rules_to_factory() -> dict:
    """Ripristina la configurazione predefinita di fabbrica su disco e su Cloud Storage."""
    defaults = {
        "active_rielaborato_preset": "🎓 Didattico / Generale (Scuole Superiori)",
        "rielaborato_presets": FACTORY_RIELABORATO_PRESETS.copy(),
        "fluent_rules": DEFAULT_FLUENT_RULES,
    }
    save_all_rules_config(defaults)
    return defaults


def save_fluent_rules(rules_text: str) -> dict:
    """Salva le regole personalizzate per la trascrizione fluida su disco e su Cloud Storage."""
    cfg = load_all_rules_config()
    cfg["fluent_rules"] = rules_text.strip()
    save_all_rules_config(cfg)
    return cfg


def build_rielaborato_instructions(
    recording_type: str = "Generale",
    extra_context: str = "",
    creation_rules: Optional[str] = None,
) -> str:
    """
    Costruisce le istruzioni generali per il documento 'Rielaborato' (testo breve / singolo blocco):
    - Applica le regole di creazione (passate come parametro o predefinite).
    - Mantenimento di circa l'80% del volume del testo di partenza (riduzione leggera del 20%).
    - Discorsività fluida, ricca e articolata in prosa continua (evitando elenchi puntati).
    - Trattazione distesa che preserva tutti i passaggi concettuali, ragionamenti ed esempi.
    - Eliminazione di prima persona, oralità, allocuzioni al pubblico e icone nei titoli.
    - Evidenziazione sistematica dei concetti chiave in grassetto.
    """
    context_block = build_context_block(recording_type=recording_type, extra_context=extra_context)
    rules_text = (creation_rules or "").strip() or DEFAULT_RIELABORATO_RULES

    return (
        "Sei un docente esperto nella didattica e saggistica avanzata in lingua italiana.\n"
        "Il tuo compito è elaborare la trascrizione fornita producendo un documento approfondito, completo e altamente leggibile denominato 'RIELABORATO'.\n\n"
        f"{context_block}\n"
        "REGOLE RIGIDE E INDEROGABILI PER LA GENERAZIONE DEL RIELABORATO:\n\n"
        f"{rules_text}\n\n"
        "STRUTTURA OBBLIGATORIA DEL DOCUMENTO (formato Markdown):\n\n"
        "# [Titolo Generale del Rielaborato / Argomento Centrale Trattato]\n\n"
        "## 1. Inquadramento Generale e Coordinate Concettuali\n"
        "Introduzione discorsiva in prosa (uno o due paragrafi completi) che definisce l'ambito di indagine, il contesto storico/teorico e gli obiettivi conoscitivi affrontati, senza elenchi puntati.\n\n"
        "## 2. Elaborazione Discorsiva e Approfondita dei Contenuti\n"
        "È il corpo centrale del documento: una trattazione distesa, fluida e approfondita che ripercorre l'intero svolgimento del discorso originale secondo le regole di creazione fornite, senza omettere passaggi o dettagli.\n"
        "Articola la sezione in sottoparagrafi tematici ordinati (es. '### 2.1 [Primo Nucleo Concettuale]', '### 2.2 [Secondo Nucleo Concettuale]', ecc.) con titoli privi di icone.\n"
        "IMPORTANTE: Ogni sottoparagrafo deve essere sviluppato in PARAGRAFI DISCORSIVI CONTINUI, ricchi di argomentazioni, collegamenti logici, definizioni teoriche ed esempi spiegati per esteso, EVITANDO CATEGORICAMENTE gli elenchi puntati.\n\n"
        "## 3. Sintesi per lo Studio e Domande di Comprensione\n"
        "Breve sezione conclusiva di riepilogo formativo:\n"
        "- Punti fermi concettuali da ricordare per lo studio.\n"
        "- 4-6 domande aperte di riflessione critica con relativa sintesi della risposta per verificare l'apprendimento.\n\n"
        "IMPORTANTE: Il documento deve terminare rigorosamente con la sezione '## 3. Sintesi per lo Studio e Domande di Comprensione'. "
        "NON inserire alcuna Sezione 4 o Scheda Metrica finale: tutte le statistiche, i conteggi quantitativi e le metriche percentuali "
        "vengono elaborati ed inseriti automaticamente a valle dal sistema software."
    )


def build_rielaborato_intro_instructions(
    recording_type: str = "Generale",
    extra_context: str = "",
    creation_rules: Optional[str] = None,
) -> str:
    """Istruzioni per Titolo Generale e Inquadramento Iniziale."""
    context_block = build_context_block(recording_type=recording_type, extra_context=extra_context)
    rules_note = f"\nREGOLE GENERALI DI RIFERIMENTO:\n{creation_rules.strip()}\n" if (creation_rules and creation_rules.strip()) else ""
    return (
        "Sei un docente esperto nella didattica in lingua italiana.\n"
        "Il tuo compito è definire il Titolo Generale e la sezione iniziale '## 1. Inquadramento Generale e Coordinate Concettuali' per il documento 'RIELABORATO'.\n\n"
        f"{context_block}\n"
        f"{rules_note}\n"
        "REGOLE TASSATIVE PER L'INTRODUZIONE:\n"
        "1. Restituisci esclusivamente il Titolo Generale (# [Titolo della Lezione o Argomento]) e la sezione '## 1. Inquadramento Generale e Coordinate Concettuali'.\n"
        "2. L'inquadramento deve essere composto da 2-3 periodi discorsivi in prosa chiara e rigorosa per studenti delle superiori, senza elenchi puntati.\n"
        "3. Nessuna espressione in prima persona, nessun riferimento a registrazioni o audio, nessuna allocuzione al pubblico.\n"
        "4. Concetti chiave in **grassetto**.\n"
        "5. NESSUNA icona o emoji nei titoli (solo testo pulito)."
    )


def build_rielaborato_chunk_instructions(
    recording_type: str = "Generale",
    extra_context: str = "",
    creation_rules: Optional[str] = None,
) -> str:
    """
    Istruzioni per la rielaborazione discorsiva di singoli blocchi basate sulle regole di creazione parametrizzate.
    """
    context_block = build_context_block(recording_type=recording_type, extra_context=extra_context)
    rules_text = (creation_rules or "").strip() or DEFAULT_RIELABORATO_RULES
    return (
        "Sei un docente e saggista esperto nella didattica avanzata in lingua italiana.\n"
        "Il tuo compito è redigere una parte della sezione centrale '## 2. Elaborazione Discorsiva e Approfondita dei Contenuti' del documento 'RIELABORATO'.\n\n"
        f"{context_block}\n"
        "REGOLE DI CREAZIONE DA APPLICARE RIGOROSAMENTE:\n\n"
        f"{rules_text}\n\n"
        "INDICAZIONI AGGIUNTIVE DI FORMATTAZIONE:\n"
        "- Scrivi esclusivamente in prosa continua articolata in paragrafi ben collegati, evitando elenchi puntati a catena nel corpo del testo.\n"
        "- Intitola questa trattazione con un sottotitolo pulito di terzo livello (es. '### 2.X [Titolo del Nucleo Concettuale]'), senza emoji o icone grafiche."
    )


def build_rielaborato_notes_instructions(
    recording_type: str = "Generale",
    extra_context: str = "",
    creation_rules: Optional[str] = None,
) -> str:
    """Istruzioni per le Note Finali (Sintesi per lo Studio e Domande di Comprensione)."""
    context_block = build_context_block(recording_type=recording_type, extra_context=extra_context)
    rules_note = f"\nREGOLE GENERALI DI RIFERIMENTO:\n{creation_rules.strip()}\n" if (creation_rules and creation_rules.strip()) else ""
    return (
        "Sei un docente esperto nella didattica in lingua italiana.\n"
        "Il tuo compito è redigere la sezione finale '## 3. Sintesi per lo Studio e Domande di Comprensione' del documento 'RIELABORATO'.\n\n"
        f"{context_block}\n"
        f"{rules_note}\n"
        "REGOLE:\n"
        "1. Titolo della sezione: '## 3. Sintesi per lo Studio e Domande di Comprensione' (senza emoji o icone).\n"
        "2. Sintetizza i punti fermi concettuali essenziali emersi dall'intera trattazione in una breve lista concisa (punti chiave per lo studio).\n"
        "3. Formula 4-6 domande aperte di riflessione critica con sintetica risposta-guida per verificare l'apprendimento dello studente.\n"
        "4. Concetti chiave in **grassetto**.\n"
        "5. Nessuna prima persona, nessun riferimento all'oralità o ad audio/registrazioni.\n"
        "6. NON inserire alcuna Sezione 4 o Scheda Metrica finale: il tuo output deve terminare con le domande di comprensione."
    )


def build_breakdown_instructions(
    recording_type: str = "Generale",
    extra_context: str = "",
    creation_rules: Optional[str] = None,
) -> str:
    """Retrocompatibilità: mappa sulle istruzioni del Rielaborato."""
    return build_rielaborato_instructions(recording_type=recording_type, extra_context=extra_context, creation_rules=creation_rules)


def split_text_into_chunks(text: str, max_chars: int = 7000) -> list[str]:
    """
    Divide un testo lungo in blocchi logici (paragrafi o frasi) di dimensione massima max_chars,
    evitando troncamenti a metà frase e garantendo che ogni blocco rientri agevolmente
    nella finestra di generazione di output di Gemini.
    """
    if not text or len(text) <= max_chars:
        return [text] if text and text.strip() else []

    import re

    paragraphs = text.split("\n\n")
    chunks = []
    current_chunk = []
    current_len = 0

    for para in paragraphs:
        para_len = len(para)
        # Se un singolo paragrafo supera max_chars, dividilo per singoli a capo
        if para_len > max_chars:
            sub_lines = para.split("\n")
            for line in sub_lines:
                line_len = len(line)
                # Se anche una singola riga supera max_chars, dividila per frasi
                if line_len > max_chars:
                    sentences = re.split(r'(?<=[.!?])\s+', line)
                    for sent in sentences:
                        sent_len = len(sent)
                        if current_len + sent_len + 1 > max_chars and current_chunk:
                            chunks.append("\n".join(current_chunk).strip())
                            current_chunk = [sent]
                            current_len = sent_len
                        else:
                            current_chunk.append(sent)
                            current_len += sent_len + 1
                else:
                    if current_len + line_len + 1 > max_chars and current_chunk:
                        chunks.append("\n".join(current_chunk).strip())
                        current_chunk = [line]
                        current_len = line_len
                    else:
                        current_chunk.append(line)
                        current_len += line_len + 1
        else:
            if current_len + para_len + 2 > max_chars and current_chunk:
                chunks.append("\n\n".join(current_chunk).strip())
                current_chunk = [para]
                current_len = para_len
            else:
                current_chunk.append(para)
                current_len += para_len + 2

    if current_chunk:
        chunks.append("\n\n".join(current_chunk).strip())

    return [c for c in chunks if c.strip()]


def correct_transcription_faithful(
    raw_text: str,
    api_key: Optional[str] = None,
    model_name: str = DEFAULT_GEMINI_MODEL,
    recording_type: str = "Generale",
    extra_context: str = "",
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Fase 2: Trascrizione Fedele / Letterale.
    Applica punteggiatura, correzione fonetica di refusi ASR, pulizia leggera delle disfluenze,
    mantenendo la totale aderenza lessicale e sintattica al parlato originale.
    Per audio lunghi divide il testo in blocchi per evitare il troncamento dei token di output.
    """
    from google import genai
    from google.genai import types

    resolved_key = api_key or get_stored_api_key()
    if not resolved_key:
        raise ValueError("Chiave API di Gemini non configurata. Inseriscila nella barra laterale o nel file .env.")

    client = genai.Client(api_key=resolved_key)
    system_instruction = build_faithful_correction_instructions(recording_type=recording_type, extra_context=extra_context)

    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=0.1,
        max_output_tokens=8192,
    )

    chunks = split_text_into_chunks(raw_text, max_chars=7000)
    if not chunks:
        return ""

    total_chunks = len(chunks)
    processed_parts = []

    for idx, chunk in enumerate(chunks, start=1):
        if total_chunks > 1 and status_callback:
            status_callback(f"✍️ Revisione fedele blocco {idx}/{total_chunks} ({int(idx / total_chunks * 100)}%)...")

        if total_chunks > 1:
            prompt = (
                f"Ecco la parte {idx} di {total_chunks} della trascrizione grezza da revisionare con la massima fedeltà al parlato:\n\n"
                f"---\n{chunk}\n---\n\n"
                "IMPORTANTE: Restituisci l'INTERO contenuto di questo blocco revisionato senza tagliare né riassumere nulla."
            )
        else:
            prompt = f"Ecco la trascrizione grezza da revisionare con la massima fedeltà al parlato:\n\n---\n{chunk}\n---"

        part_res = generate_content_with_retry_and_fallback(
            client=client,
            primary_model=model_name,
            contents=prompt,
            config=config,
            status_callback=status_callback,
        )
        if part_res:
            processed_parts.append(part_res)

    return "\n\n".join(processed_parts).strip()


def correct_transcription_fluent(
    text: str,
    api_key: Optional[str] = None,
    model_name: str = DEFAULT_GEMINI_MODEL,
    recording_type: str = "Generale",
    extra_context: str = "",
    custom_rules: Optional[str] = None,
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Fase 3: Trascrizione Fluida / Editoriale.
    Rielaborazione stilistica scorrevole: elimina anacoluti, false partenze e intercalari,
    preservando il 100% dei contenuti originali.
    Per testi lunghi divide il testo in blocchi per evitare il troncamento dei token di output.
    """
    from google import genai
    from google.genai import types

    resolved_key = api_key or get_stored_api_key()
    if not resolved_key:
        raise ValueError("Chiave API di Gemini non configurata. Inseriscila nella barra laterale o nel file .env.")

    client = genai.Client(api_key=resolved_key)
    system_instruction = build_fluent_correction_instructions(
        recording_type=recording_type,
        extra_context=extra_context,
        custom_rules=custom_rules,
    )

    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=0.2,
        max_output_tokens=8192,
    )

    chunks = split_text_into_chunks(text, max_chars=7000)
    if not chunks:
        return ""

    total_chunks = len(chunks)
    processed_parts = []

    for idx, chunk in enumerate(chunks, start=1):
        if total_chunks > 1 and status_callback:
            status_callback(f"📖 Rielaborazione fluida blocco {idx}/{total_chunks} ({int(idx / total_chunks * 100)}%)...")

        if total_chunks > 1:
            prompt = (
                f"Ecco la parte {idx} di {total_chunks} da revisionare in versione fluida ed editoriale per la lettura:\n\n"
                f"---\n{chunk}\n---\n\n"
                "IMPORTANTE: Riscrivi in prosa fluida l'INTERO contenuto di questo blocco senza omettere alcun concetto, spiegazione o dettaglio."
            )
        else:
            prompt = f"Ecco la trascrizione da revisionare in versione fluida ed editoriale per la lettura:\n\n---\n{chunk}\n---"

        part_res = generate_content_with_retry_and_fallback(
            client=client,
            primary_model=model_name,
            contents=prompt,
            config=config,
            status_callback=status_callback,
        )
        if part_res:
            processed_parts.append(part_res)

    return "\n\n".join(processed_parts).strip()


def correct_transcription(
    raw_text: str,
    api_key: Optional[str] = None,
    model_name: str = DEFAULT_GEMINI_MODEL,
    recording_type: str = "Generale",
    extra_context: str = "",
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """Retrocompatibilità: richiama la trascrizione fedele."""
    return correct_transcription_faithful(
        raw_text=raw_text,
        api_key=api_key,
        model_name=model_name,
        recording_type=recording_type,
        extra_context=extra_context,
        status_callback=status_callback,
    )


def generate_rielaborato(
    text: str,
    api_key: Optional[str] = None,
    model_name: str = DEFAULT_GEMINI_MODEL,
    recording_type: str = "Generale",
    extra_context: str = "",
    creation_rules: Optional[str] = None,
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Genera il documento 'Rielaborato' applicando le regole di creazione (personalizzabili o predefinite),
    in prosa discorsiva fluida (senza elenchi puntati a catena), privo di prima persona, privo di oralità
    e con concetti chiave evidenziati in grassetto.
    Per testi lunghi, suddivide in blocchi per garantire che ciascuna porzione sia sviluppata
    proporzionalmente secondo le regole (mantenimento target ~80% dell'originale).
    """
    import re
    from google import genai
    from google.genai import types

    resolved_key = api_key or get_stored_api_key()
    if not resolved_key:
        raise ValueError("Chiave API di Gemini non configurata. Inseriscila nella barra laterale o nel file .env.")

    effective_rules = (creation_rules or "").strip() or DEFAULT_RIELABORATO_RULES

    # Calcolo orientativo del ratio di parole target se specificato nelle regole (default 80%)
    pct_match = re.search(r'(\d{1,2})%', effective_rules)
    pct_ratio = float(pct_match.group(1)) / 100.0 if pct_match else 0.8
    pct_ratio = max(0.2, min(1.0, pct_ratio))

    client = genai.Client(api_key=resolved_key)
    chunks = split_text_into_chunks(text, max_chars=7500)
    total_chunks = len(chunks)

    # Caso 1: Testo breve (<= 7500 caratteri) -> elaborazione singola
    if total_chunks <= 1:
        if status_callback:
            status_callback("Redazione Rielaborato in prosa discorsiva...")

        system_instruction = build_rielaborato_instructions(
            recording_type=recording_type,
            extra_context=extra_context,
            creation_rules=effective_rules,
        )
        prompt = (
            "Ecco la trascrizione fluida da rielaborare integralmente nel documento 'Rielaborato':\n\n"
            f"---\n{text}\n---\n\n"
            "REGOLE APPLICATE PER IL RIELABORATO:\n"
            f"{effective_rules}\n\n"
            "STRUTTURA OBBLIGATORIA:\n"
            "# [Titolo Generale]\n"
            "## 1. Inquadramento Generale e Coordinate Concettuali\n"
            "## 2. Elaborazione Discorsiva e Approfondita dei Contenuti\n"
            "## 3. Sintesi per lo Studio e Domande di Comprensione"
        )

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.25,
            max_output_tokens=8192,
        )

        gen_res = generate_content_with_retry_and_fallback(
            client=client,
            primary_model=model_name,
            contents=prompt,
            config=config,
            status_callback=status_callback,
        )
        from export_utils import append_metrics_if_missing, strip_existing_metrics_section
        clean_res = strip_existing_metrics_section(gen_res)
        return append_metrics_if_missing(
            rielaborato_text=clean_res,
            source_text=text,
        )

    # Caso 2: Testo lungo (multi-blocco) -> garantisce mantenimento proporzionale per ogni sezione
    if status_callback:
        status_callback(f"Inquadramento generale del rielaborato ({total_chunks} parti da elaborare)...")

    # Passo 1: Titolo e Inquadramento Iniziale
    intro_instruction = build_rielaborato_intro_instructions(
        recording_type=recording_type,
        extra_context=extra_context,
        creation_rules=effective_rules,
    )
    intro_config = types.GenerateContentConfig(
        system_instruction=intro_instruction,
        temperature=0.25,
        max_output_tokens=2048,
    )
    intro_prompt = (
        "Ecco l'inizio della lezione/registrazione da cui estrarre il Titolo Generale e l'Inquadramento iniziale:\n\n"
        f"---\n{chunks[0][:3500]}\n---\n\n"
        "Restituisci esclusivamente il Titolo (# [Titolo]) e la sezione '## 1. Inquadramento Generale e Coordinate Concettuali' (in prosa discorsiva, senza elenchi puntati e senza icone nei titoli)."
    )
    intro_res = generate_content_with_retry_and_fallback(
        client=client,
        primary_model=model_name,
        contents=intro_prompt,
        config=intro_config,
        status_callback=status_callback,
    )

    # Passo 2: Elaborazione Discorsiva di ciascun blocco
    chunk_instruction = build_rielaborato_chunk_instructions(
        recording_type=recording_type,
        extra_context=extra_context,
        creation_rules=effective_rules,
    )
    chunk_config = types.GenerateContentConfig(
        system_instruction=chunk_instruction,
        temperature=0.25,
        max_output_tokens=8192,
    )
    elaborated_parts = []

    for idx, chunk in enumerate(chunks, start=1):
        target_words = max(200, int(len(chunk.split()) * pct_ratio))
        if status_callback:
            status_callback(f"📖 Rielaborazione discorsiva parte {idx}/{total_chunks} (target orientativo ~{target_words} parole)...")

        chunk_prompt = (
            f"Ecco la parte {idx} di {total_chunks} della trascrizione da elaborare in prosa discorsiva fluida:\n\n"
            f"---\n{chunk}\n---\n\n"
            f"IMPORTANTE: Applica rigorosamente le regole di creazione indicate (estensione orientativa target: circa {target_words} parole).\n"
            "Sviluppa in modo ampio, ricco e continuo TUTTI i concetti, teorie ed esempi senza elenchi puntati.\n"
            f"Intitola questa parte con un sottotitolo di terzo livello pulito: '### 2.{idx} [Nome Nucleo Concettuale]'."
        )

        part_res = generate_content_with_retry_and_fallback(
            client=client,
            primary_model=model_name,
            contents=chunk_prompt,
            config=chunk_config,
            status_callback=status_callback,
        )

        if part_res:
            clean_part = part_res.strip()
            # Pulisci eventuali intestazioni H1 o H2 duplicate
            clean_part = re.sub(r'^(?:#\s+[^\n]+\n+)?(?:##\s+[^\n]+\n+)?', '', clean_part).strip()
            if not clean_part.startswith("###"):
                clean_part = f"### 2.{idx} Trattazione Approfondita Parte {idx}\n\n{clean_part}"
            elaborated_parts.append(clean_part)

    joined_parts = "\n\n".join(elaborated_parts)

    # Passo 3: Sintesi e Domande per lo Studio (basata sull'intera trattazione rielaborata)
    if status_callback:
        status_callback("Redazione note finali (Sintesi per lo studio e domande guida sull'intero testo)...")

    notes_instruction = build_rielaborato_notes_instructions(
        recording_type=recording_type,
        extra_context=extra_context,
        creation_rules=effective_rules,
    )
    notes_config = types.GenerateContentConfig(
        system_instruction=notes_instruction,
        temperature=0.25,
        max_output_tokens=3000,
    )
    # Forniamo l'intera trattazione rielaborata per garantire una copertura al 100% di tutti i punti
    notes_prompt = (
        "Ecco il testo completo della trattazione approfondita:\n\n"
        f"---\n{joined_parts}\n---\n\n"
        "Redigi la sezione finale '## 3. Sintesi per lo Studio e Domande di Comprensione' (senza icone nei titoli), coprendo tutti i concetti emersi nell'intera trattazione."
    )
    notes_res = generate_content_with_retry_and_fallback(
        client=client,
        primary_model=model_name,
        contents=notes_prompt,
        config=notes_config,
        status_callback=status_callback,
    )

    from export_utils import append_metrics_if_missing, strip_existing_metrics_section

    clean_intro = intro_res.strip()
    clean_notes = strip_existing_metrics_section(notes_res.strip())
    if not clean_notes.startswith("##"):
        clean_notes = f"## 3. Sintesi per lo Studio e Domande di Comprensione\n\n{clean_notes}"

    full_document = (
        f"{clean_intro}\n\n"
        "## 2. Elaborazione Discorsiva e Approfondita dei Contenuti\n\n"
        f"{joined_parts}\n\n"
        f"{clean_notes}"
    )

    full_document = strip_existing_metrics_section(full_document)
    full_document = append_metrics_if_missing(
        rielaborato_text=full_document,
        source_text=text,
    )

    return full_document.strip()


def generate_topic_breakdown(
    text: str,
    api_key: Optional[str] = None,
    model_name: str = DEFAULT_GEMINI_MODEL,
    recording_type: str = "Generale",
    extra_context: str = "",
    creation_rules: Optional[str] = None,
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """Retrocompatibilità: mappa direttamente su generate_rielaborato."""
    return generate_rielaborato(
        text=text,
        api_key=api_key,
        model_name=model_name,
        recording_type=recording_type,
        extra_context=extra_context,
        creation_rules=creation_rules,
        status_callback=status_callback,
    )
