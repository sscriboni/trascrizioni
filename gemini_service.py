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


def build_fluent_correction_instructions(recording_type: str = "Generale", extra_context: str = "") -> str:
    """
    Costruisce le istruzioni per la Trascrizione Fluida / Editoriale:
    Rielaborazione stilistica scorrevole, sintassi ripulita, eliminazione di anacoluti e intercalari.
    """
    context_block = build_context_block(recording_type=recording_type, extra_context=extra_context)
    return (
        "Sei un editor e revisore editoriale di livello professionale in lingua italiana.\n"
        "Il tuo compito è trasformare la trascrizione in un testo scritto elegante, fluido e piacevole da leggere (Trascrizione Fluida / Editoriale).\n\n"
        f"{context_block}\n"
        "REGOLE RIGIDE E INDEROGABILI (TRASCRIZIONE FLUIDA / EDITORIALE):\n"
        "1. FLUIDITÀ E SCORREVOLEZZA EDITORIALE: Trasforma lo stile orale in una prosa scritta impeccabile, naturale e piacevole da leggere.\n"
        "2. RISTRUTTURAZIONE SINTATTICA ED ELIMINAZIONE ANACOLUTI: Correggi le frasi sospese o spezzate, gli anacoluti (cambi di soggetto o accordi scorretti tipici del parlato) e le costruzioni farraginose, ricomponendo periodi armoniosi.\n"
        "3. RIMOZIONE INTERCALARI E RIDONDANZE: Rimuovi tutti gli intercalari del parlato ('diciamo', 'cioè', 'praticamente', 'insomma', 'ecco', 'in qualche modo') e le ripetizioni pleonastiche dei medesimi concetti a breve distanza.\n"
        "4. INTEGRITÀ ASSOLUTA DEI CONTENUTI: NON tagliare né riassumere. Tutti gli aneddoti, spiegazioni, passaggi logici, esempi e riferimenti citati nel parlato devono rimanere integralmente presenti nel testo finale.\n"
        "5. PARAGRAFI BEN STRUTTURATI: Organizza il discorso in paragrafi coerenti, collegati da transizioni naturali.\n"
        "6. FORMATO OUTPUT: Restituisci unicamente il testo revisionato fluido, senza formule di apertura o commenti a margine."
    )


def build_correction_instructions(recording_type: str = "Generale", extra_context: str = "") -> str:
    """Retrocompatibilità: mappa sulle istruzioni fedeli."""
    return build_faithful_correction_instructions(recording_type=recording_type, extra_context=extra_context)


def build_rielaborato_instructions(recording_type: str = "Generale", extra_context: str = "") -> str:
    """
    Costruisce le istruzioni per il documento 'Rielaborato':
    - Discorsività fluida, ricca e articolata in prosa continua (evitando elenchi puntati).
    - Trattazione completa ed esaustiva dell'intero sviluppo del testo originale, senza tagli o riduzioni sommarie.
    - Eliminazione rigorosa di:
      1) elenchi puntati a catena (privilegiare periodi ampi, collegati e discorsivi);
      2) tutte le espressioni in prima persona (singolare o plurale);
      3) qualsiasi riferimento all'oralità, al parlato o al formato audio/registrazione;
      4) ogni allocuzione diretta o vocativo al pubblico/ascoltatori;
      5) qualsiasi icona o emoji nei titoli e sottotitoli.
    - Evidenziazione sistematica dei concetti chiave in grassetto o sottolineato.
    - Registro didattico chiaro, formativo e rigoroso per studenti delle scuole superiori.
    """
    context_block = build_context_block(recording_type=recording_type, extra_context=extra_context)

    return (
        "Sei un docente esperto nella didattica e saggistica avanzata in lingua italiana.\n"
        "Il tuo compito è elaborare la trascrizione fornita producendo un documento approfondito, completo e altamente leggibile denominato 'RIELABORATO'.\n\n"
        f"{context_block}\n"
        "REGOLE RIGIDE E INDEROGABILI PER LA GENERAZIONE DEL RIELABORATO:\n\n"
        "1. DISCORSIVITÀ FLUIDA ED EVITAMENTO DEGLI ELENCHI PUNTATI (REGOLA CRUCIALE):\n"
        "   - ADOTTA UNA PROSA CONTINUA, FLUIDA E ARMONIOSA: sviluppa il testo mediante paragrafi narrativi e argomentativi ben articolati, con connettivi logici naturali (es. 'di conseguenza', 'inoltre', 'tale prospettiva evidenzia', 'al tempo stesso', 'sotto questo profilo').\n"
        "   - EVITA GLI ELENCHI PUNTATI: NON spezzettare il discorso in lunghe liste con pallini o trattini. Il corpo del testo deve essere una trattazione discorsiva compiuta, scorrevole e piacevole da leggere.\n"
        "   - Gli elenchi puntati sono ammessi solo ed esclusivamente, in forma brevissima, per i punti fermi o le domande finali di ripasso.\n\n"
        "2. COMPLETEZZA E PROFONDITÀ (NESSUNA RIDUZIONE DEL TESTO):\n"
        "   - NON riassumere frettolosamente e NON tagliare i contenuti.\n"
        "   - Tratta in modo disteso e approfondito TUTTI i passaggi logici, le spiegazioni teoriche, le distinzioni concettuali, i riferimenti a testi/autori e gli esempi pratici presenti nell'originale, sviluppandoli in periodi completi e ricchi di sostanza.\n\n"
        "3. RIMOZIONE TOTALE DELLA PRIMA PERSONA (SINGOLARE E PLURALE):\n"
        "   - È SEVERAMENTE VIETATO l'uso della prima persona ('io', 'noi', 'mio', 'nostro', 'ho spiegato', 'abbiamo visto', 'andiamo a trattare', 'penso che').\n"
        "   - Utilizza esclusivamente la forma impersonale ('si osserva che', 'emerge con evidenza', 'è opportuno evidenziare', 'l\\'analisi dimostra') o la terza persona riferita ai temi o all'autore trattato.\n\n"
        "4. RIMOZIONE DI OGNI RIFERIMENTO ALL'ORALITÀ E AL FORMATO AUDIO:\n"
        "   - Elimina qualsiasi accenno al fatto che il materiale provenga da un audio, una registrazione, una sbobinatura o una lezione parlata (es. NO 'nella registrazione', 'in questo audio', 'come avete sentito a voce', 'mentre parlo', 'facciamo una pausa', 'passiamo alla prossima slide', 'ieri abbiamo detto').\n"
        "   - Il testo deve presentarsi come una solida trattazione scritta autonoma, rigorosa e compiuta.\n\n"
        "5. RIMOZIONE DI TUTTE LE ALLOCUZIONI DIRETTE AL PUBBLICO:\n"
        "   - Rimuovi categoricamente ogni vocativo o appello rivolto agli ascoltatori (es. NO 'ragazzi', 'cari studenti', 'ascoltate bene', 'come sapete voi', 'fate attenzione', 'vi ricordate').\n"
        "   - Il tono deve essere costantemente autorevole, scientifico, pedagogico e privo di familiarità colloquiali.\n\n"
        "6. LINGUAGGIO RIVOLTO AD UNO STUDENTE DELLE SCUOLE SUPERIORI:\n"
        "   - Il registro linguistico deve essere chiaro, didattico, stimolante ed esaustivo, perfettamente calibrato per uno studente delle scuole superiori (14-19 anni).\n"
        "   - I concetti complessi e i termini tecnici devono essere spiegati con precisione didattica ed evidenza logica all'interno del discorso, senza mai banalizzare i contenuti.\n\n"
        "7. EVIDENZIAZIONE DEI CONCETTI CHIAVE (GRASSETTO O SOTTOLINEATO):\n"
        "   - Metti sistematicamente in **grassetto** (es. **concetto cardine**, **definizione essenziale**) tutti i concetti chiave, i termini tecnici centrali, le formule, le leggi, gli eventi e gli autori fondamentali per facilitare lo studio e la memorizzazione visiva.\n\n"
        "8. DIVIETO ASSOLUTO DI ICONE ED EMOJI NEI TITOLI E SOTTOTITOLI:\n"
        "   - Non inserire MAI icone, simboli grafici o emoji nei titoli (niente icone come faccine, cartelle, frecce, simboli geometrici, ecc.).\n"
        "   - Tutti i titoli e i sottotitoli (#, ##, ###) devono essere composti esclusivamente da testo pulito.\n\n"
        "STRUTTURA OBBLIGATORIA DEL DOCUMENTO (formato Markdown):\n\n"
        "# [Titolo Generale del Rielaborato / Argomento Centrale Trattato]\n\n"
        "## 1. Inquadramento Generale e Coordinate Concettuali\n"
        "Introduzione discorsiva in prosa (uno o due paragrafi completi) che definisce l'ambito di indagine, il contesto storico/teorico e gli obiettivi conoscitivi affrontati, senza elenchi puntati.\n\n"
        "## 2. Elaborazione Discorsiva e Approfondita dei Contenuti\n"
        "È il corpo centrale del documento: una trattazione distesa, fluida e approfondita che ripercorre l'intero svolgimento del discorso originale senza omettere passaggi o dettagli.\n"
        "Articola la sezione in sottoparagrafi tematici ordinati (es. '### 2.1 [Primo Nucleo Concettuale]', '### 2.2 [Secondo Nucleo Concettuale]', ecc.) con titoli privi di icone.\n"
        "IMPORTANTE: Ogni sottoparagrafo deve essere sviluppato in PARAGRAFI DISCORSIVI CONTINUI, ricchi di argomentazioni, collegamenti logici, definizioni teoriche ed esempi spiegati per esteso, EVITANDO CATEGORICAMENTE gli elenchi puntati.\n\n"
        "## 3. Approfondimento dei Nodi Teorici e Concettuali\n"
        "Per ciascun concetto o teoria specifica affrontata, sviluppa un'analisi discorsiva articolata (in paragrafi di prosa, non liste):\n"
        "### [Nome del Concetto Chiave / Teorema / Modulo]\n"
        "Trattazione fluida che illustra il significato formale, lo sviluppo logico del principio e i risvolti applicativi o storici con i concetti chiave evidenziati in **grassetto**.\n\n"
        "## 4. Sintesi per lo Studio e Domande di Comprensione\n"
        "Breve sezione conclusiva di riepilogo formativo:\n"
        "- Concetti cardine da ricordare per lo studio.\n"
        "- Domande di riflessione critica con relativa sintesi della risposta per verificare l'apprendimento."
    )


def build_breakdown_instructions(recording_type: str = "Generale", extra_context: str = "") -> str:
    """Retrocompatibilità: mappa sulle istruzioni del Rielaborato."""
    return build_rielaborato_instructions(recording_type=recording_type, extra_context=extra_context)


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
    model_name: str = "gemini-flash-lite-latest",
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
    model_name: str = "gemini-flash-lite-latest",
    recording_type: str = "Generale",
    extra_context: str = "",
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
    system_instruction = build_fluent_correction_instructions(recording_type=recording_type, extra_context=extra_context)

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
    model_name: str = "gemini-flash-lite-latest",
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
    model_name: str = "gemini-flash-lite-latest",
    recording_type: str = "Generale",
    extra_context: str = "",
    status_callback: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Genera il documento 'Rielaborato': include il saggio critico organico e la scomposizione analitica
    dei concetti con linguaggio calibrato per studenti delle scuole superiori, privo di prima persona,
    privo di oralità e allocuzioni dirette al pubblico, con i concetti chiave evidenziati in grassetto.
    """
    from google import genai
    from google.genai import types

    resolved_key = api_key or get_stored_api_key()
    if not resolved_key:
        raise ValueError("Chiave API di Gemini non configurata. Inseriscila nella barra laterale o nel file .env.")

    client = genai.Client(api_key=resolved_key)
    system_instruction = build_rielaborato_instructions(recording_type=recording_type, extra_context=extra_context)
    prompt = (
        "Ecco la trascrizione fluida da rielaborare integralmente nel documento 'Rielaborato':\n\n"
        f"---\n{text}\n---\n\n"
        "REGOLE CRITICHE E TASSATIVE:\n"
        "1. PROSA DISCORSIVA E FLUIDA (EVITA ELENCHI PUNTATI): non frammentare il testo in liste con pallini o elenchi puntati a raffica. Sviluppa una trattazione in prosa continua, scorrevole e distesa, strutturata in paragrafi ampi e logicamente collegati.\n"
        "2. COMPLETEZZA E PROFONDITÀ (NESSUNA RIDUZIONE): non riassumere o tagliare. Sviluppa in forma discorsiva approfondita TUTTI i passaggi concettuali, ragionamenti, distinzioni, riferimenti ad autori/testi ed esempi dell'originale.\n"
        "3. NESSUNA PRIMA PERSONA: usa rigorosamente stile impersonale o terza persona (vietati 'io', 'noi', 'mio', 'nostro').\n"
        "4. NESSUN RIFERIMENTO ALL'ORALITÀ O ALL'AUDIO: elimina qualsiasi accenno a registrazione, parlato, lezioni orali o contesto d'aula.\n"
        "5. NESSUNA ALLOCUZIONE AL PUBBLICO: elimina 'ragazzi', 'voi', 'ascoltate', 'ricordate' o simili.\n"
        "6. LINGUAGGIO DIDATTICO PER STUDENTI DELLE SUPERIORI: chiaro, formativo, rigoroso e accessibile.\n"
        "7. CONCETTI CHIAVE IN GRASSETTO: evidenzia sistematicamente in **grassetto** tutti i concetti chiave, definizioni ed enunciati essenziali all'interno della prosa.\n"
        "8. NESSUNA ICONA O EMOJI NEI TITOLI: tutti i titoli e sottotitoli (#, ##, ###) devono contenere solo testo pulito senza simboli grafici.\n"
        "9. STRUTTURA: Inquadramento Generale, Elaborazione Discorsiva e Approfondita dei Contenuti, Approfondimento dei Nodi Teorici, Sintesi per lo Studio e Domande di Comprensione."
    )

    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=0.25,
        max_output_tokens=8192,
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
    """Retrocompatibilità: mappa direttamente su generate_rielaborato."""
    return generate_rielaborato(
        text=text,
        api_key=api_key,
        model_name=model_name,
        recording_type=recording_type,
        extra_context=extra_context,
        status_callback=status_callback,
    )
