import os
import time
from pathlib import Path
from typing import Optional, Callable
from dotenv import load_dotenv

ENV_PATH = Path(__file__).parent / ".env"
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


FALLBACK_MODELS = [
    "gemini-flash-lite-latest",
    "gemini-3.5-flash-lite",
    "gemini-flash-latest",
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
    model_name: str = "gemini-flash-lite-latest",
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

def build_correction_instructions(recording_type: str = "Generale", extra_context: str = "") -> str:
    """Costruisce le istruzioni di revisione formale adattate al tipo di registrazione."""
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

    return (
        "Sei un editor e revisore di testi orali di livello professionale in lingua italiana.\n"
        "Il tuo compito è revisionare la trascrizione grezza di una registrazione audio.\n\n"
        f"{type_context}"
        f"{notes_section}\n"
        "REGOLE RIGIDE E INDEROGABILI:\n"
        "1. FEDELTÀ ASSOLUTA: NON riassumere, NON sintetizzare, NON tagliare né eliminare frasi, concetti, aneddoti o dettagli. Il testo deve contenere la totalità dei contenuti originali.\n"
        "2. CORREZIONE FONETICA E ORTOGRAFICA: Correggi i tipici errori dell'ASR (parole scambiate per omofonia, termini tecnici del settore, nomi propri, acronimi deformati).\n"
        "3. PUNTEGGIATURA E MAIUSCOLE: Ricostruisci una punteggiatura naturale, chiara e accurata (punti, virgole, due punti, punti interrogativi, virgolette per i discorsi diretti).\n"
        "4. DIVISIONE IN PARAGRAFI: Raggruppa i periodi in paragrafi logici per rendere il testo altamente leggibile e scorrevole.\n"
        "5. PULIZIA DISFLUENZE: Rimuovi le esitazioni vocali e gli intercalari involontari ('ehm', 'uhm', 'cioè... cioè', ripetizioni identiche accidentali di parole), mantenendo inalterato il registro espressivo dell'interlocutore.\n"
        "6. FORMATO OUTPUT: Restituisci esclusivamente il testo corretto e revisionato, senza commenti introduttivi o note a margine."
    )


def build_breakdown_instructions(recording_type: str = "Generale", extra_context: str = "") -> str:
    """Costruisce la struttura del report finale con dettaglio argomenti su misura per il contesto."""
    rec_lower = recording_type.lower()
    notes_section = ""
    if extra_context and extra_context.strip():
        notes_section = f"\nTermini e note di contesto indicate dall'utente: {extra_context.strip()}\n"

    if "lezione" in rec_lower or "didattic" in rec_lower:
        structure = (
            "LINEE GUIDA PER LA STRUTTURA DEL DOCUMENTO DIDATTICO (Markdown):\n\n"
            "# 🎓 [Titolo della Lezione o Argomento Didattico Centrale]\n\n"
            "## 1. 🎯 Panoramica della Lezione & Obiettivi Didattici\n"
            "- Breve sintesi (3-5 frasi) sulla materia, argomento della giornata e collegamento con lezioni precedenti.\n"
            "- Obiettivi di apprendimento e competenze che la lezione intende trasmettere.\n\n"
            "## 2. 🗂️ Scomposizione per Argomenti e Concetti Spiegati\n"
            "Identifica ciascun concetto, teorema, modello o modulo affrontato dal docente. Per OGNUNO di essi, crea una sezione dedicata:\n\n"
            "### 🔹 Concetto / Argomento: [Nome Chiaro del Tema o Teorema]\n"
            "- **Definizione o Enunciato Chiave**: spiegazione formale e concettuale rigorosa del principio trattato.\n"
            "- **Analisi Approfondita & Dimostrazioni**: sviluppo logico della spiegazione, passaggi teorici o dimostrazioni fornite dal docente.\n"
            "- **Esempi Pratici ed Esercizi Citati**: numeri, casi studio applicativi, problemi svolti o aneddoti didattici per chiarire il concetto.\n\n"
            "(Ripeti questa struttura dettagliata per tutti i punti affrontati a lezione).\n\n"
            "## 3. 💡 Punti Chiave per l'Esame & Domande Ricorrenti\n"
            "- Concetti su cui il docente si è soffermato maggiormente o ha segnalato come 'importanti per l'esame'.\n"
            "- Eventuali dubbi o domande posti dagli studenti e relativa spiegazione del docente.\n\n"
            "## 4. 📚 Riferimenti Bibliografici, Testi e Compiti Assegnati\n"
            "- Testi, capitoli del libro, articoli o esercizi/dispense consigliati per lo studio individuale."
        )
    elif "riunione" in rec_lower or "meeting" in rec_lower or "lavoro" in rec_lower:
        structure = (
            "LINEE GUIDA PER LA STRUTTURA DEL VERBALE ESECUTIVO (Markdown):\n\n"
            "# 💼 [Titolo Sintetico della Riunione / Progetto]\n\n"
            "## 1. 🎯 Ordine del Giorno & Panoramica\n"
            "- Scopo del meeting, contesto aziendale e partecipanti coinvolti (se citati).\n\n"
            "## 2. 🗂️ Dettaglio per Questioni e Temi Discussi\n"
            "Identifica ciascun punto all'ordine del giorno o problema affrontato. Per OGNUNO di essi crea una sezione:\n\n"
            "### 🔹 Tema: [Nome Chiaro della Questione]\n"
            "- **Situazione Attuale & Criticità**: problema, dato o aggiornamento presentato.\n"
            "- **Discussione & Punti di Vista**: posizioni emerse, perplessità, alternative valutate tra i partecipanti.\n"
            "- **Orientamento o Soluzione Emersa**: direzione concordata o chiarimenti forniti.\n\n"
            "(Ripeti questa struttura per tutti i temi trattati).\n\n"
            "## 3. ⚖️ Decisioni Prese e Accordi\n"
            "- Elenco puntuale, categorico e non ambiguo di tutte le decisioni approvate o confermate.\n\n"
            "## 4. 🚀 Piano di Azione Operativo (To-Do List)\n"
            "- Tabella o elenco strutturato con: **Azione da svolgere**, **Responsabile**, **Scadenza / Priorità**."
        )
    elif "intervista" in rec_lower or "podcast" in rec_lower:
        structure = (
            "LINEE GUIDA PER LA STRUTTURA DELL'INTERVISTA / PODCAST (Markdown):\n\n"
            "# 🎙️ [Titolo dell'Intervista o della Puntata]\n\n"
            "## 1. 🎯 Profilo degli Interlocutori & Tema della Conversazione\n"
            "- Chi è l'ospite, qual è il tema conduttore e il filo rosso dell'episodio.\n\n"
            "## 2. 🗂️ Domande Salienti & Temi Approfonditi\n"
            "Per ciascun blocco o domanda rilevante:\n\n"
            "### 🔹 Tema: [Argomento della Domanda]\n"
            "- **Quesito Posto**: domanda dell'intervistatore o spunto di discussione.\n"
            "- **Visione e Risposta dell'Ospite**: riflessioni, aneddoti, spiegazioni ed esperienze personali raccontate.\n"
            "- **Spunto Chiave (Takeaway)**: l'insegnamento o l'idea centrale emersa.\n\n"
            "## 3. 💬 Citazioni Memorabili & Passaggi Chiave\n"
            "- Le frasi più d'impatto o le definizioni più efficaci pronunciate durante la conversazione.\n\n"
            "## 4. 🏁 Conclusioni e Messaggio Finale\n"
            "- Il messaggio conclusivo lasciato dall'ospite o la sintesi finale della puntata."
        )
    elif "seminario" in rec_lower or "conferenza" in rec_lower:
        structure = (
            "LINEE GUIDA PER LA STRUTTURA DELLA CONFERENZA / SEMINARIO (Markdown):\n\n"
            "# 🏛️ [Titolo del Seminario o Intervento]\n\n"
            "## 1. 🎯 Abstract & Obiettivo dell'Intervento\n"
            "- Presentazione del relatore, ambito disciplinare e tesi di fondo presentata.\n\n"
            "## 2. 🗂️ Svolgimento della Relazione & Tesi Sostenute\n"
            "Per ciascuna sezione dell'intervento:\n\n"
            "### 🔹 Argomento: [Titolo del Modulo]\n"
            "- **Problema o Tesi**: la premessa presentata dal relatore.\n"
            "- **Argomentazione & Sviluppo Concettuale**: la spiegazione teorica o metodologica.\n"
            "- **Dati, Casi Studio o Evidenze**: numeri, ricerche e fonti citate a supporto.\n\n"
            "## 3. ❓ Sintesi Sessione Q&A (Domande & Risposte)\n"
            "- Le domande poste dal pubblico e le risposte/chiarimenti del relatore.\n\n"
            "## 4. 🌟 Conclusioni e Punti Salienti (Key Takeaways)\n"
            "- I concetti cardine da portare a casa."
        )
    else:
        structure = (
            "LINEE GUIDA PER LA STRUTTURA DEL DOCUMENTO (Markdown):\n\n"
            "# 📌 [Titolo Sintetico ed Evocativo dell'Audio]\n\n"
            "## 1. 🎯 Panoramica Generale\n"
            "- Breve introduzione (3-5 frasi) su contesto, scopo della registrazione e soggetti coinvolti.\n\n"
            "## 2. 🗂️ Dettaglio per Argomenti Trattati\n"
            "Identifica ciascun argomento, tema o capitolo rilevante emerso durante la registrazione. Per OGNUNO di essi:\n\n"
            "### 🔹 Argomento: [Nome Chiaro del Tema]\n"
            "- **Contesto & Obiettivo**: perché se ne parla e situazione presentata.\n"
            "- **Analisi Approfondita & Punti Chiave**: concetti espressi, argomentazioni e dettagli.\n"
            "- **Esempi e Casi Pratici**: evidenze, numeri, aneddoti o chiarimenti rilevanti.\n\n"
            "## 3. ⚖️ Decisioni Prese e Conclusioni\n"
            "- Elenco sintetico e puntuale di tutte le conclusioni confermate e punti fermi.\n\n"
            "## 4. 🚀 Azioni Operative & Prossimi Passi (To-Do)\n"
            "- Tabella o elenco strutturato con azioni da compiere, responsabili e scadenze (se presenti)."
        )

    return (
        f"Sei un analista esperto nella documentazione esecutiva e sintesi di registrazioni orali di lunga durata (circa 1 ora).\n"
        f"Il tuo obiettivo è produrre un report approfondito con DETTAGLIO PER ARGOMENTI TRATTATI basato sul testo fornito.\n"
        f"Contesto della registrazione: {recording_type}.\n"
        f"{notes_section}\n"
        f"{structure}\n\n"
        "Mantieni uno stile chiaro, professionale, ben impaginato e ricco di sostanza."
    )


def correct_transcription(
    raw_text: str,
    api_key: Optional[str] = None,
    model_name: str = "gemini-flash-lite-latest",
    recording_type: str = "Generale",
    extra_context: str = "",
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Stadio 1: Primo livello di correzione della trascrizione.
    Applica punteggiatura, corregge refusi fonetici, struttura in paragrafi
    e rimuove intercalari, garantendo al 100% la fedeltà al parlato originale
    e adattandosi al tipo di registrazione (es. lezione universitaria o riunione).
    """
    from google import genai
    from google.genai import types

    resolved_key = api_key or get_stored_api_key()
    if not resolved_key:
        raise ValueError("Chiave API di Gemini non configurata. Inseriscila nella barra laterale o nel file .env.")

    client = genai.Client(api_key=resolved_key)
    system_instruction = build_correction_instructions(recording_type=recording_type, extra_context=extra_context)
    prompt = f"Ecco la trascrizione grezza da revisionare e correggere:\n\n---\n{raw_text}\n---"

    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=0.2,
    )

    return generate_content_with_retry_and_fallback(
        client=client,
        primary_model=model_name,
        contents=prompt,
        config=config,
        status_callback=status_callback,
    )


def generate_topic_breakdown(
    text: str,
    api_key: Optional[str] = None,
    model_name: str = "gemini-flash-lite-latest",
    recording_type: str = "Generale",
    extra_context: str = "",
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Stadio 2: Analisi strutturata con Dettaglio per Argomenti Trattati,
    adattando la scomposizione e le sezioni alla tipologia di registrazione.
    """
    from google import genai
    from google.genai import types

    resolved_key = api_key or get_stored_api_key()
    if not resolved_key:
        raise ValueError("Chiave API di Gemini non configurata. Inseriscila nella barra laterale o nel file .env.")

    client = genai.Client(api_key=resolved_key)
    system_instruction = build_breakdown_instructions(recording_type=recording_type, extra_context=extra_context)
    prompt = f"Ecco la trascrizione (corretta) da cui estrarre il report con Dettaglio per Argomenti Trattati:\n\n---\n{text}\n---"

    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=0.3,
    )

    return generate_content_with_retry_and_fallback(
        client=client,
        primary_model=model_name,
        contents=prompt,
        config=config,
        status_callback=status_callback,
    )
