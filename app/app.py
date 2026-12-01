import os
import re
import time
import datetime
import tempfile
from pathlib import Path
import streamlit as st

from transcription_service import transcribe_whisper, transcribe_gemini_audio
from gemini_service import (
    get_stored_api_key,
    save_api_key,
    correct_transcription_faithful,
    correct_transcription_fluent,
    correct_transcription,
    generate_rielaborato,
    generate_topic_breakdown,
    DEFAULT_RIELABORATO_RULES,
    PODCAST_INFORMATICA_RIELABORATO_RULES,
    FACTORY_RIELABORATO_PRESETS,
    RIELABORATO_RULE_PRESETS,
    DEFAULT_FLUENT_RULES,
    load_all_rules_config,
    save_all_rules_config,
    save_rielaborato_preset,
    delete_rielaborato_preset,
    reset_rules_to_factory,
    save_fluent_rules,
    export_rules_config_json,
    import_rules_config_json,
    get_gcs_config_bucket_name,
)
from export_utils import (
    save_transcription_session,
    generate_base_prefix,
    generate_zip_name,
    create_zip_archive_bytes,
    create_batch_zip_archive_bytes,
    create_rielaborato_pdf_bytes,
    move_to_processed_audio,
    parse_audio_date_time,
    format_fluent_txt,
    format_fluent_md,
    format_header_rielaborato,
    append_metrics_if_missing,
    update_existing_processed_documents,
    AUDIO_INPUT_DIR,
    AUDIO_PROCESSED_DIR,
    OUTPUT_DIR,
    RIELABORATI_DIR,
    TRASCRIZIONI_DIR,
    AUDIO_TTS_DIR,
    ZIP_DIR,
    LOGS_DIR,
)
from tts_service import (
    generate_tts_audio,
    clean_text_for_tts,
    AVAILABLE_VOICES,
    DEFAULT_VOICE,
)
from drive_service import (
    download_file_from_google_drive,
    download_multiple_files_from_google_drive,
    extract_gdrive_file_id,
)
from audio_utils import (
    concatenate_audio_files,
    format_seconds,
    get_media_info,
    get_media_duration,
)

def format_elapsed(seconds: float) -> str:
    """Formatta una durata in secondi in formato leggibile (es. '12.4s', '2m 15s', '1h 04m 10s')."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    total_sec = int(round(seconds))
    hrs = total_sec // 3600
    mins = (total_sec % 3600) // 60
    secs = total_sec % 60
    if hrs > 0:
        return f"{hrs}h {mins:02d}m {secs:02d}s"
    return f"{mins}m {secs:02d}s"


st.set_page_config(
    page_title="Studio Trascrizioni & Analisi Gemini",
    page_icon="🎙️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Stile CSS per rendere i controlli di collasso/espansione della barra laterale ben evidenti
st.markdown(
    """
    <style>
    /* Pulsante di espansione barra laterale (quando collassata) */
    [data-testid="stSidebarCollapsedControl"] {
        display: flex !important;
        visibility: visible !important;
        background-color: #f1f5f9;
        border: 1px solid #cbd5e1;
        border-radius: 8px;
        padding: 4px 8px;
        margin: 6px;
        box-shadow: 0 1px 3px rgba(0,0,0,0.08);
        transition: all 0.2s ease-in-out;
    }
    [data-testid="stSidebarCollapsedControl"]:hover {
        background-color: #e2e8f0;
        border-color: #2563eb;
        box-shadow: 0 2px 6px rgba(37,99,235,0.2);
    }
    /* Pulsante di chiusura sidebar (quando aperta) */
    [data-testid="stSidebarCollapseButton"] button {
        background-color: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 6px;
    }
    [data-testid="stSidebarCollapseButton"] button:hover {
        background-color: #e2e8f0;
        border-color: #2563eb;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Inizializzazione Session State
if "raw_text" not in st.session_state:
    st.session_state.raw_text = ""
if "srt_text" not in st.session_state:
    st.session_state.srt_text = ""
if "fluent_text" not in st.session_state:
    st.session_state.fluent_text = ""
if "rielaborato_text" not in st.session_state:
    st.session_state.rielaborato_text = ""

# Inizializzazione Regole Memorizzate da File (rules_presets.json)
saved_rules_config = load_all_rules_config()
if "rielaborato_presets" not in st.session_state:
    st.session_state.rielaborato_presets = saved_rules_config.get("rielaborato_presets", FACTORY_RIELABORATO_PRESETS.copy())
if "active_rielaborato_preset" not in st.session_state:
    st.session_state.active_rielaborato_preset = saved_rules_config.get(
        "active_rielaborato_preset", list(st.session_state.rielaborato_presets.keys())[0]
    )
if "rielaborato_rules" not in st.session_state:
    st.session_state.rielaborato_rules = st.session_state.rielaborato_presets.get(
        st.session_state.active_rielaborato_preset, DEFAULT_RIELABORATO_RULES
    )
if "fluent_rules" not in st.session_state:
    st.session_state.fluent_rules = saved_rules_config.get("fluent_rules", DEFAULT_FLUENT_RULES)
# Alias retrocompatibilità
if "breakdown_text" not in st.session_state:
    st.session_state.breakdown_text = ""
if "faithful_text" not in st.session_state:
    st.session_state.faithful_text = ""
if "corrected_text" not in st.session_state:
    st.session_state.corrected_text = ""
if "current_audio_name" not in st.session_state:
    st.session_state.current_audio_name = ""
if "saved_paths" not in st.session_state:
    st.session_state.saved_paths = {}
if "audio_topic" not in st.session_state:
    st.session_state.audio_topic = ""
if "audio_date" not in st.session_state:
    st.session_state.audio_date = None
if "audio_time" not in st.session_state:
    st.session_state.audio_time = None
if "gdrive_downloaded_items" not in st.session_state:
    st.session_state.gdrive_downloaded_items = []
if "audio_parts" not in st.session_state:
    st.session_state.audio_parts = []
if "concat_cache_key" not in st.session_state:
    st.session_state.concat_cache_key = ""
if "concatenated_audio_path" not in st.session_state:
    st.session_state.concatenated_audio_path = None
if "source_files_to_move" not in st.session_state:
    st.session_state.source_files_to_move = []
if "lesson_groups" not in st.session_state:
    st.session_state.lesson_groups = [
        {
            "id": 1,
            "files": [],
            "topic": "",
            "specify_dt": True,
            "date": datetime.date.today(),
            "time": datetime.time(9, 0),
        }
    ]
if "next_lesson_id" not in st.session_state:
    st.session_state.next_lesson_id = 2
if "batch_results" not in st.session_state:
    st.session_state.batch_results = []

# --- SIDEBAR: Configurazione (Collassabile) ---
with st.sidebar:
    st.title("⚙️ Impostazioni")
    st.caption("💡 Fai clic sulla freccia in alto a sinistra (**◀**) per chiudere questa colonna e avere tutto lo schermo a disposizione.")

    with st.expander("🔑 Google Gemini API", expanded=True):
        stored_key = get_stored_api_key() or ""
        api_key_input = st.text_input(
            "Chiave API:",
            value=stored_key,
            type="password",
            help="Inserisci la tua chiave API di Google AI Studio (Gemini). Verrà utilizzata per l'analisi e la correzione.",
        )

        col_key_save, col_key_status = st.columns([1, 1])
        with col_key_save:
            if st.button("💾 Salva in .env"):
                if api_key_input.strip():
                    save_api_key(api_key_input)
                    st.success("Chiave salvata!")
                else:
                    st.warning("Inserisci una chiave valida.")

        with col_key_status:
            if api_key_input.strip():
                st.caption("🟢 Chiave presente")
            else:
                st.caption("🔴 Chiave mancante")

    with st.expander("🎙️ Modelli & Motore Trascrizione", expanded=True):
        engine_choice = st.radio(
            "Modalità ASR:",
            options=["Cloud: Gemini Audio (Rapido ⚡)", "Locale: faster-whisper (Offline 🔒)"],
            index=0,
            help="Gemini Audio carica il file su File API e trascrive 1 ora di audio in circa 1-2 minuti. Whisper elabora in locale su CPU senza usare internet.",
        )

        whisper_model = "small"
        if "faster-whisper" in engine_choice:
            whisper_model = st.selectbox(
                "Modello Whisper:",
                options=["tiny", "base", "small", "medium", "large-v3"],
                index=2,
                help="'small' offre il miglior compromesso tra velocità e accuratezza su CPU. 'medium' è più preciso ma più lento per file da 1 ora.",
            )

        gemini_model = st.selectbox(
            "Modello Gemini:",
            options=[
                "gemini-3.5-flash-lite",
                "gemini-3.1-flash-lite",
                "gemini-2.5-flash-lite",
                "gemini-3.8-flash",
                "gemini-3.5-flash",
                "gemini-2.5-flash",
                "gemini-2.5-pro",
            ],
            index=0,
            help="gemini-3.5-flash-lite è ultra-veloce, compatibile con l'API stabile v1 e ha altissima disponibilità per evitare l'errore di sovraccarico temporaneo (503).",
        )

        gemini_overlap_sec = 10
        if "Gemini Audio" in engine_choice:
            gemini_overlap_sec = st.slider(
                "Overlap segmenti audio (secondi):",
                min_value=0,
                max_value=30,
                value=10,
                step=5,
                help="Sovrapposizione tra segmenti consecutivi per file lunghi (>22 min): evita allucinazioni e tagli di parole ai confini. Imposta 0 per disattivare.",
            )

    with st.expander("🔊 Sintesi Vocale (Text-to-Speech)", expanded=False):
        tts_voice = st.selectbox(
            "Voce Narrante (Edge TTS):",
            options=list(AVAILABLE_VOICES.keys()),
            format_func=lambda k: AVAILABLE_VOICES[k],
            index=0,
            help="Voci neurali naturali in lingua italiana di alta qualità."
        )
        tts_rate = st.select_slider(
            "Velocità di lettura:",
            options=["-20%", "-10%", "+0%", "+10%", "+20%", "+30%"],
            value="+0%",
            help="Regola la cadenza della voce sintetizzata (+0% velocità naturale)."
        )

    with st.expander("📂 Cartelle di Lavoro", expanded=False):
        st.caption(f"📥 **Input audio:** `{AUDIO_INPUT_DIR.resolve()}`")
        st.caption(f"📦 **Audio elaborati:** `{AUDIO_PROCESSED_DIR.resolve()}`")
        st.caption(f"📑 **Rielaborati (.md):** `{RIELABORATI_DIR.resolve()}`")
        st.caption(f"✍️ **Trascrizioni (.txt):** `{TRASCRIZIONI_DIR.resolve()}`")
        st.caption(f"🔊 **Audio TTS (.mp3):** `{AUDIO_TTS_DIR.resolve()}`")
        st.caption(f"🗜️ **Archivi (.zip):** `{ZIP_DIR.resolve()}`")
        st.caption(f"📋 **Log:** `{LOGS_DIR.resolve()}`")
        if st.button("🔄 Aggiorna intestazioni file esistenti", help="Applica retroattivamente durata audio e statistiche sorgente/prodotto a tutti i file già presenti in output/"):
            with st.spinner("Aggiornamento intestazioni in corso..."):
                updated = update_existing_processed_documents()
                st.success(f"Aggiornate intestazioni su {len(updated)} lezioni esistenti!")
                st.rerun()

# --- AREA PRINCIPALE ---
st.title("🎙️ Studio Trascrizioni & Analisi Gemini")
st.markdown(
    "Trascrivi registrazioni di lunga durata (~1 ora o lezioni complete a più parti), ottieni una **Trascrizione Fluida** "
    "e il documento **Rielaborato** (saggio critico organico e scomposizione concettuale per studenti delle scuole superiori)."
)

# Selezione sorgente audio
audio_source_type = st.radio(
    "Seleziona origine audio:",
    options=[
        "Cartella locale 'audio' 📂",
        "Carica file (Drag & Drop)",
        "Link Google Drive ☁️",
    ],
    horizontal=True,
)

workspace_dir = Path(__file__).resolve().parent.parent
media_extensions = {".mp3", ".mp4", ".wav", ".m4a", ".ogg", ".aac", ".wma", ".flac", ".webm", ".mkv"}

# Lista delle lezioni configurate pronte per l'elaborazione del lotto
configured_lessons = []

# 1. ORIGINE: CARTELLA LOCALE 'audio' (MULTI-LEZIONE IN BATCH)
if audio_source_type == "Cartella locale 'audio' 📂":
    all_available_files = [
        f.name for f in sorted(AUDIO_INPUT_DIR.iterdir())
        if f.is_file() and f.suffix.lower() in media_extensions
    ]
    if not all_available_files:
        st.info(
            f"📂 Nessun file multimediale rilevato nella cartella `audio/` (`{AUDIO_INPUT_DIR.resolve()}`).\n\n"
            "Copia qui i file audio o video da elaborare per comporre le lezioni."
        )
    else:
        st.markdown("#### 📚 Composizione Lezioni del Lotto")
        st.caption(
            "Crea una o più lezioni selezionando i rispettivi file audio e assegnando titolo e data/ora. "
            "I file assegnati a una lezione vengono automaticamente esclusi dalle altre per evitare duplicazioni."
        )

        groups_to_render = st.session_state.lesson_groups
        total_groups = len(groups_to_render)

        for g_idx, grp in enumerate(groups_to_render, start=1):
            with st.container(border=True):
                col_c1, col_c2 = st.columns([4, 1])
                with col_c1:
                    topic_label = grp.get("topic") or (grp["files"][0] if grp.get("files") else f"Lezione {g_idx}")
                    st.markdown(f"##### 📖 Lezione {g_idx}: *{topic_label}*")
                with col_c2:
                    if total_groups > 1:
                        if st.button("🗑️ Rimuovi", key=f"btn_del_grp_{grp['id']}", use_container_width=True):
                            st.session_state.lesson_groups = [g for g in groups_to_render if g["id"] != grp["id"]]
                            st.rerun()

                # Esclusione automatica dei file già assegnati alle altre lezioni
                assigned_elsewhere = set()
                for other_g in groups_to_render:
                    if other_g["id"] != grp["id"]:
                        assigned_elsewhere.update(other_g.get("files", []))

                available_for_grp = [fn for fn in all_available_files if fn not in assigned_elsewhere]
                current_selected = [fn for fn in grp.get("files", []) if fn in available_for_grp]

                selected_files = st.multiselect(
                    f"File audio/video per la Lezione {g_idx} (in ordine di ascolto):",
                    options=available_for_grp,
                    default=current_selected,
                    key=f"ms_grp_{grp['id']}",
                    help="Seleziona uno o più file per questa specifica lezione. Se selezioni più file, verranno uniti in sequenza automatica."
                )
                grp["files"] = selected_files

                col_t, col_dt_chk, col_dt, col_tm = st.columns([2.5, 1.1, 1.2, 1.2])
                with col_t:
                    t_val = st.text_input(
                        "Nome / Argomento lezione:",
                        value=grp.get("topic", ""),
                        key=f"top_{grp['id']}",
                        placeholder="es. DirittoPrivato_Lezione1",
                        help="Un vocabolo o titolo (senza spazi) usato nei nomi dei file generati."
                    )
                    clean_t = re.sub(r'[^a-zA-Z0-9_\-]', '', t_val.strip())
                    grp["topic"] = clean_t
                with col_dt_chk:
                    st.write("")
                    st.write("")
                    use_dt = st.checkbox("Data/Ora", value=grp.get("specify_dt", True), key=f"chk_dt_{grp['id']}")
                    grp["specify_dt"] = use_dt
                with col_dt:
                    if use_dt:
                        d_val = st.date_input("Data:", value=grp.get("date") or datetime.date.today(), key=f"date_{grp['id']}")
                        grp["date"] = d_val
                    else:
                        grp["date"] = None
                with col_tm:
                    if use_dt:
                        tm_val = st.time_input("Ora:", value=grp.get("time") or datetime.datetime.now().time().replace(second=0, microsecond=0), key=f"time_{grp['id']}")
                        grp["time"] = tm_val
                    else:
                        grp["time"] = None

                if selected_files:
                    first_file = selected_files[0]
                    prev_zip = generate_zip_name(
                        original_filename=first_file,
                        topic=grp.get("topic"),
                        audio_date=grp.get("date"),
                        audio_time=grp.get("time"),
                    )
                    multi_note = f" (🔗 {len(selected_files)} parti da unificare)" if len(selected_files) > 1 else ""
                    st.caption(f"📦 Archivio ZIP previsto: **`{prev_zip}`**{multi_note}")

        # Pulsanti gestione lotto
        col_add_btn, col_rst_btn, col_stats = st.columns([1.5, 1.5, 2.0])
        with col_add_btn:
            if st.button("➕ Aggiungi un'altra Lezione", use_container_width=True):
                st.session_state.lesson_groups.append({
                    "id": st.session_state.next_lesson_id,
                    "files": [],
                    "topic": "",
                    "specify_dt": True,
                    "date": datetime.date.today(),
                    "time": datetime.datetime.now().time().replace(second=0, microsecond=0),
                })
                st.session_state.next_lesson_id += 1
                st.rerun()
        with col_rst_btn:
            if st.button("🔄 Resetta composizione", use_container_width=True):
                st.session_state.lesson_groups = [{
                    "id": 1,
                    "files": [],
                    "topic": "",
                    "specify_dt": True,
                    "date": datetime.date.today(),
                    "time": datetime.datetime.now().time().replace(second=0, microsecond=0),
                }]
                st.session_state.next_lesson_id = 2
                st.rerun()
        with col_stats:
            valid_grps = [g for g in st.session_state.lesson_groups if g.get("files")]
            tot_audios = sum(len(g.get("files", [])) for g in valid_grps)
            st.info(f"📋 **Lotto configurato:** {len(valid_grps)} lezioni ({tot_audios} file audio)")

        for g in st.session_state.lesson_groups:
            if g.get("files"):
                configured_lessons.append({
                    "source_type": "local",
                    "files": g["files"],
                    "topic": g.get("topic") or re.sub(r'[^a-zA-Z0-9_\-]', '', Path(g["files"][0]).stem),
                    "date": g.get("date"),
                    "time": g.get("time"),
                })

# 2. ORIGINE: CARICA FILE (DRAG & DROP)
elif audio_source_type == "Carica file (Drag & Drop)":
    uploaded_files = st.file_uploader(
        "Trascina qui uno o più file audio o video della lezione:",
        type=["mp3", "mp4", "wav", "m4a", "ogg", "aac", "webm", "flac"],
        accept_multiple_files=True,
        help="Puoi caricare un singolo file audio oppure selezionare più parti: verranno concatenate automaticamente.",
    )
    col_t_drop, col_dt_drop = st.columns([1.5, 1.5])
    with col_t_drop:
        dd_topic_raw = st.text_input("Nome / Argomento della lezione:", value=st.session_state.get("audio_topic", ""), placeholder="es. DirittoPrivato_Lezione1")
        dd_topic = re.sub(r'[^a-zA-Z0-9_\-]', '', dd_topic_raw.strip())
    with col_dt_drop:
        col_d1, col_d2 = st.columns([1, 1])
        with col_d1:
            dd_date = st.date_input("Data audio:", value=datetime.date.today(), key="dd_date")
        with col_d2:
            dd_time = st.time_input("Ora audio:", value=datetime.datetime.now().time().replace(second=0, microsecond=0), key="dd_time")

    if uploaded_files:
        temp_dir = Path(tempfile.gettempdir()) / "trascrizioni_upload"
        temp_dir.mkdir(parents=True, exist_ok=True)
        saved_paths = []
        for f in uploaded_files:
            p = temp_dir / f.name
            p.write_bytes(f.getbuffer())
            saved_paths.append(str(p))

        configured_lessons.append({
            "source_type": "upload",
            "files": saved_paths,
            "topic": dd_topic or Path(saved_paths[0]).stem,
            "date": dd_date,
            "time": dd_time,
        })
        st.info(f"📁 {len(uploaded_files)} file caricati pronti all'elaborazione.")

# 3. ORIGINE: GOOGLE DRIVE
else:
    st.info(
        "💡 **Come usare Google Drive:** Incolla uno o più link di condivisione di Google Drive (uno per riga se la lezione è suddivisa in più file audio). "
        "Assicurati che su Drive i file siano impostati con **'Chiunque abbia il link può visualizzare'**."
    )
    col_gdrive_url, col_gdrive_act = st.columns([3, 1])
    with col_gdrive_url:
        gdrive_url_input = st.text_area(
            "Link Google Drive (inserisci uno o più link, uno per riga):",
            placeholder="es. https://drive.google.com/file/d/1A2B3C.../view?usp=sharing",
            height=90,
        )
    with col_gdrive_act:
        st.write("")
        st.write("")
        download_gdrive_btn = st.button("📥 Importa da Drive", use_container_width=True)

    col_t_gd, col_dt_gd = st.columns([1.5, 1.5])
    with col_t_gd:
        gd_topic_raw = st.text_input("Nome / Argomento della lezione:", value=st.session_state.get("audio_topic", ""), placeholder="es. DirittoPrivato_Lezione1", key="gd_topic")
        gd_topic = re.sub(r'[^a-zA-Z0-9_\-]', '', gd_topic_raw.strip())
    with col_dt_gd:
        col_gd_d, col_gd_t = st.columns([1, 1])
        with col_gd_d:
            gd_date = st.date_input("Data audio:", value=datetime.date.today(), key="gd_date")
        with col_gd_t:
            gd_time = st.time_input("Ora audio:", value=datetime.datetime.now().time().replace(second=0, microsecond=0), key="gd_time")

    if download_gdrive_btn and gdrive_url_input.strip():
        raw_lines = [l.strip() for l in gdrive_url_input.strip().splitlines() if l.strip()]
        if raw_lines:
            status_dl = st.status(f"Download di {len(raw_lines)} file da Google Drive in corso...", expanded=True)
            try:
                def on_dl_prog(idx, total, msg):
                    status_dl.write(f"📥 [{idx}/{total}] {msg}")

                downloaded = download_multiple_files_from_google_drive(
                    raw_lines,
                    progress_callback=on_dl_prog
                )
                st.session_state.gdrive_downloaded_items = downloaded
                status_dl.update(label=f"✅ {len(downloaded)} file scaricati con successo da Google Drive!", state="complete")
            except Exception as e:
                status_dl.update(label=f"❌ Errore durante il download da Drive: {e}", state="error")
                st.error(f"❌ {e}")

    if st.session_state.gdrive_downloaded_items:
        valid_items = [p for p, _ in st.session_state.gdrive_downloaded_items if Path(p).is_file()]
        if valid_items:
            configured_lessons.append({
                "source_type": "gdrive",
                "files": valid_items,
                "topic": gd_topic or Path(valid_items[0]).stem,
                "date": gd_date,
                "time": gd_time,
            })
            st.info(f"☁️ {len(valid_items)} file scaricati da Drive pronti all'elaborazione.")

# Configurazione Contesto Registrazione
st.subheader("🎯 Tipologia & Contesto della Registrazione")
col_tipo, col_custom = st.columns([1.3, 1.7])

with col_tipo:
    rec_type_choice = st.selectbox(
        "Seleziona il tipo di audio:",
        options=[
            "🎓 Lezione universitaria / Didattica",
            "💼 Riunione di lavoro / Meeting aziendale",
            "🎙️ Intervista / Podcast",
            "🎙️💻 Podcast di Informatica / Tech",
            "🏛️ Seminario / Conferenza / Speech",
            "📝 Generale / Nota vocale",
            "✏️ Altro (personalizzato)",
        ],
        index=0,
        help="Adatta la correzione fonetica dei termini tecnici e la struttura esecutiva del report tematico."
    )

custom_type_val = ""
if "Altro" in rec_type_choice:
    with col_custom:
        custom_type_val = st.text_input(
            "Specifica il tipo di registrazione:",
            placeholder="es. Colloquio clinico, Sessione di coaching, Esame orale...",
            help="Descrivi in poche parole il formato dell'audio."
        )

effective_rec_type = custom_type_val.strip() if ("Altro" in rec_type_choice and custom_type_val.strip()) else rec_type_choice

extra_context_notes = st.text_input(
    "💡 Note di contesto o termini specialistici (opzionale):",
    placeholder="es. Materia: Diritto Privato; termini: usucapione, sinallagma; docente: Prof. Bianchi...",
    help="Inserisci parole chiave insolite, nomi propri, acronimi o l'argomento: Gemini li userà come riferimento per azzerare gli errori di trascrizione."
)

with st.expander("⚙️ Regole di Trascrizione & Rielaborato (personalizzabili e memorizzabili)", expanded=False):
    tab_rules_rielab, tab_rules_fluent, tab_rules_backup = st.tabs([
        "📑 Regole Rielaborato (Profili & Personalizzazione)",
        "✍️ Regole Trascrizione Fluida",
        "💾 Backup & Persistenza Cloud",
    ])

    with tab_rules_rielab:
        st.caption(
            "Personalizza le direttive che Gemini applica per redigere il documento **Rielaborato** "
            "(stile, volume ~80%, registro, formattazione concetti chiave). Tutte le modifiche possono essere memorizzate su disco."
        )

        presets_dict = st.session_state.get("rielaborato_presets", FACTORY_RIELABORATO_PRESETS)
        preset_names = list(presets_dict.keys())

        # Se l'utente seleziona il tipo audio Podcast Informatica, seleziona automaticamente il profilo dedicato
        if "Informatica" in rec_type_choice and "🎙️💻 Podcast di Informatica & Tecnologia" in preset_names:
            if st.session_state.get("_prev_rec_type") != rec_type_choice:
                st.session_state.active_rielaborato_preset = "🎙️💻 Podcast di Informatica & Tecnologia"
                st.session_state.rielaborato_rules = presets_dict["🎙️💻 Podcast di Informatica & Tecnologia"]
                st.session_state._prev_rec_type = rec_type_choice
        else:
            st.session_state._prev_rec_type = rec_type_choice

        current_active = st.session_state.get("active_rielaborato_preset", preset_names[0])
        if current_active not in preset_names:
            current_active = preset_names[0]
            st.session_state.active_rielaborato_preset = current_active
        active_idx = preset_names.index(current_active)

        col_p1, col_p2 = st.columns([3.2, 1.3])
        with col_p1:
            selected_preset_name = st.selectbox(
                "Profilo attivo di regole:",
                options=preset_names,
                index=active_idx,
                key="sb_active_rielab_preset",
                help="Seleziona il profilo di regole da applicare o modificare."
            )
        with col_p2:
            st.write("")
            st.write("")
            if st.button("📥 Ricarica Profilo", key="btn_load_active_preset", use_container_width=True):
                st.session_state.active_rielaborato_preset = selected_preset_name
                st.session_state.rielaborato_rules = presets_dict[selected_preset_name]
                st.rerun()

        if selected_preset_name != st.session_state.active_rielaborato_preset:
            st.session_state.active_rielaborato_preset = selected_preset_name
            st.session_state.rielaborato_rules = presets_dict[selected_preset_name]
            st.rerun()

        area_key = f"area_rules_{st.session_state.active_rielaborato_preset}"
        rules_input_val = st.text_area(
            f"Regole applicate al profilo '{st.session_state.active_rielaborato_preset}':",
            value=st.session_state.get("rielaborato_rules", presets_dict.get(st.session_state.active_rielaborato_preset, DEFAULT_RIELABORATO_RULES)),
            height=220,
            key=area_key,
            help="Modifica queste direttive per personalizzare la generazione del saggio/rielaborato."
        )
        st.session_state.rielaborato_rules = rules_input_val

        col_save, col_new, col_del = st.columns([1.7, 1.9, 1.4])
        with col_save:
            if st.button("💾 Memorizza Modifiche", use_container_width=True, help="Salva le modifiche apportate a questo profilo su disco"):
                cfg = save_rielaborato_preset(st.session_state.active_rielaborato_preset, rules_input_val, set_as_active=True)
                st.session_state.rielaborato_presets = cfg["rielaborato_presets"]
                st.toast(f"✅ Regole memorizzate su disco per '{st.session_state.active_rielaborato_preset}'!")
                st.rerun()

        with col_new:
            with st.popover("➕ Salva come nuovo profilo...", use_container_width=True):
                new_preset_name = st.text_input("Nome nuovo profilo:", placeholder="es. 🎧 Tech Podcast Personale")
                if st.button("Salva e Memorizza", key="btn_save_new_preset", use_container_width=True):
                    clean_name = new_preset_name.strip()
                    if clean_name:
                        cfg = save_rielaborato_preset(clean_name, rules_input_val, set_as_active=True)
                        st.session_state.rielaborato_presets = cfg["rielaborato_presets"]
                        st.session_state.active_rielaborato_preset = clean_name
                        st.session_state.rielaborato_rules = rules_input_val
                        st.toast(f"✅ Profilo '{clean_name}' creato e memorizzato su disco!")
                        st.rerun()
                    else:
                        st.warning("Specifica un nome per il profilo.")

        with col_del:
            is_base = st.session_state.active_rielaborato_preset in FACTORY_RIELABORATO_PRESETS
            if st.button("🗑️ Elimina Profilo", disabled=is_base, use_container_width=True, help="I profili base di fabbrica non possono essere eliminati"):
                cfg = delete_rielaborato_preset(st.session_state.active_rielaborato_preset)
                st.session_state.rielaborato_presets = cfg["rielaborato_presets"]
                st.session_state.active_rielaborato_preset = cfg["active_rielaborato_preset"]
                st.session_state.rielaborato_rules = st.session_state.rielaborato_presets[st.session_state.active_rielaborato_preset]
                st.toast("🗑️ Profilo eliminato.")
                st.rerun()

        st.write("")
        col_rst, _ = st.columns([2.5, 2.5])
        with col_rst:
            if st.button("🔄 Ripristina profili predefiniti di fabbrica", key="btn_reset_all_rules"):
                cfg = reset_rules_to_factory()
                st.session_state.rielaborato_presets = cfg["rielaborato_presets"]
                st.session_state.active_rielaborato_preset = cfg["active_rielaborato_preset"]
                st.session_state.rielaborato_rules = st.session_state.rielaborato_presets[st.session_state.active_rielaborato_preset]
                st.session_state.fluent_rules = cfg["fluent_rules"]
                st.toast("🔄 Profili ripristinati alle impostazioni di fabbrica.")
                st.rerun()

    with tab_rules_fluent:
        st.caption(
            "Personalizza le direttive che Gemini applica per la redazione della **Trascrizione Fluida** "
            "(rimozione intercalari, riorganizzazione sintattica, scorrevolezza editoriale). Le modifiche possono essere memorizzate su disco."
        )
        fluent_rules_val = st.text_area(
            "Regole applicate alla Trascrizione Fluida:",
            value=st.session_state.get("fluent_rules", DEFAULT_FLUENT_RULES),
            height=200,
            key="area_fluent_rules",
            help="Modifica queste regole per personalizzare la trascrizione fluida ed editoriale."
        )
        st.session_state.fluent_rules = fluent_rules_val

        col_sf, col_rf = st.columns([2, 3])
        with col_sf:
            if st.button("💾 Memorizza Regole Trascrizione", key="btn_save_fluent_rules", use_container_width=True):
                save_fluent_rules(fluent_rules_val)
                st.toast("✅ Regole di trascrizione fluida memorizzate con successo su disco!")
                st.rerun()
        with col_rf:
            if st.button("🔄 Ripristina regole di trascrizione predefinite", key="btn_reset_fluent_rules"):
                save_fluent_rules(DEFAULT_FLUENT_RULES)
                st.session_state.fluent_rules = DEFAULT_FLUENT_RULES
                st.toast("🔄 Regole di trascrizione fluida ripristinate ai valori predefiniti.")
                st.rerun()

    with tab_rules_backup:
        st.caption(
            "Gestisci il salvataggio permanente delle regole e dei parametri di rielaborazione. "
            "Su Google Cloud Run, i parametri vengono sincronizzati automaticamente su Google Cloud Storage per non perdersi ad ogni aggiornamento o riavvio."
        )

        # Stato della persistenza Cloud Storage
        gcs_bucket = get_gcs_config_bucket_name()
        if gcs_bucket:
            st.success(f"🟢 **Persistenza Cloud attiva**: i parametri sono sincronizzati automaticamente con il bucket `gs://{gcs_bucket}/rules_presets.json`.")
        else:
            st.info("⚪ **Persistenza Locale**: i parametri sono salvati nel file `rules_presets.json` locale. Su Google Cloud Run puoi impostare la variabile d'ambiente `GCS_CONFIG_BUCKET` per abilitare la persistenza automatica sul cloud.")

        col_bk1, col_bk2 = st.columns([1, 1], gap="medium")

        with col_bk1:
            st.markdown("##### 📥 Esporta Configurazione")
            st.write("Scarica tutti i profili e le regole personalizzate come file JSON sul tuo computer.")
            current_config_json = export_rules_config_json()
            st.download_button(
                label="📥 Scarica rules_presets.json",
                data=current_config_json,
                file_name="rules_presets.json",
                mime="application/json",
                use_container_width=True,
                help="Scarica il file di configurazione con tutti i profili e le regole correnti."
            )

        with col_bk2:
            st.markdown("##### 📤 Importa Configurazione")
            st.write("Carica un file `rules_presets.json` per ripristinare i profili di regole salvati.")
            uploaded_json_file = st.file_uploader(
                "Seleziona file JSON:",
                type=["json"],
                key="uploader_rules_presets_json",
                help="Carica un file JSON contenente i profili di regole."
            )
            if uploaded_json_file is not None:
                if st.button("🚀 Applica e Memorizza Configurazione", use_container_width=True, type="primary"):
                    try:
                        content_str = uploaded_json_file.getvalue().decode("utf-8")
                        success, msg, new_cfg = import_rules_config_json(content_str)
                        if success:
                            st.session_state.rielaborato_presets = new_cfg["rielaborato_presets"]
                            st.session_state.active_rielaborato_preset = new_cfg["active_rielaborato_preset"]
                            st.session_state.rielaborato_rules = new_cfg["rielaborato_presets"].get(
                                new_cfg["active_rielaborato_preset"], DEFAULT_RIELABORATO_RULES
                            )
                            st.session_state.fluent_rules = new_cfg.get("fluent_rules", DEFAULT_FLUENT_RULES)
                            st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)
                    except Exception as ex:
                        st.error(f"Errore nella lettura del file: {ex}")

st.divider()

# Controlli di esecuzione
col_btn, col_chk1, col_chk2, col_chk3, col_chk4 = st.columns([1.8, 1.15, 0.95, 1.05, 1.0])

n_ready = len(configured_lessons)
btn_label = f"🚀 Avvia Elaborazione del Lotto ({n_ready} lezioni)" if n_ready > 1 else ("🚀 Avvia Elaborazione (1 lezione)" if n_ready == 1 else "🚀 Avvia Elaborazione")

with col_btn:
    start_btn = st.button(btn_label, type="primary", use_container_width=True, disabled=(n_ready == 0))

with col_chk1:
    do_fluent = st.checkbox(
        "1. Trascrizione Fluida",
        value=True,
        help="Trascrive l'audio ed elabora la trascrizione fluida ed editoriale (senza intercalari)."
    )
with col_chk2:
    do_rielaborato = st.checkbox(
        "2. Rielaborato",
        value=False,
        help="Opzionale: genera il saggio critico organico e approfondito in prosa fluida (~80% del volume) per studenti."
    )
with col_chk3:
    do_tts = st.checkbox(
        "3. Audio (TTS)",
        value=False,
        help="Opzionale: crea un file audio MP3 della trascrizione generato con sintesi vocale neurale."
    )
with col_chk4:
    do_zip = st.checkbox(
        "4. Archivio ZIP",
        value=False,
        help="Opzionale: crea l'archivio ZIP completo (con PDF del rielaborato se generato, report e log) in output/zip/."
    )

# ESECUZIONE DELLA PIPELINE MULTI-LEZIONE IN BATCH
if start_btn:
    if not configured_lessons:
        st.error("Seleziona almeno un file audio per almeno una lezione prima di avviare il processo.")
    else:
        active_key = api_key_input.strip()
        needs_transcription = do_fluent or do_tts or do_rielaborato
        needs_gemini = ("Gemini Audio" in engine_choice and needs_transcription) or do_fluent or do_rielaborato
        if needs_gemini and not active_key:
            st.error("È richiesta la Chiave API di Gemini per completare i passaggi selezionati. Inseriscila nella barra laterale.")
        else:
            total_lessons = len(configured_lessons)
            batch_results = []
            batch_t0 = time.perf_counter()

            prog_master = st.progress(0.0)
            status_master = st.empty()

            for idx, lesson in enumerate(configured_lessons, start=1):
                lesson_topic = lesson.get("topic") or f"Lezione_{idx}"
                lesson_files = lesson.get("files", [])
                lesson_date = lesson.get("date")
                lesson_time = lesson.get("time")
                source_type = lesson.get("source_type", "local")
                lesson_t0 = time.perf_counter()
                timings = {}

                status_master.markdown(f"### ⏳ Elaborazione Lezione {idx}/{total_lessons}: **{lesson_topic}**")

                with st.status(f"Lezione {idx}/{total_lessons}: {lesson_topic} ({len(lesson_files)} file)", expanded=True) as status_box:
                    lesson_ops_log = []
                    try:
                        lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Avvio elaborazione lezione: '{lesson_topic}' ({len(lesson_files)} file)")
                        # 1. Preparazione file (singolo o concatenazione)
                        if source_type == "local":
                            source_paths = [str(AUDIO_INPUT_DIR / fn) for fn in lesson_files]
                        else:
                            source_paths = [str(fn) for fn in lesson_files]

                        if len(source_paths) == 1:
                            cur_audio_path = source_paths[0]
                            cur_audio_name = Path(cur_audio_path).name
                            single_dur = get_media_duration(cur_audio_path)
                            single_dur_str = format_seconds(single_dur) if single_dur > 0 else ""
                            cur_parts = [{
                                "part": 1,
                                "name": cur_audio_name,
                                "path": cur_audio_path,
                                "duration_seconds": single_dur,
                                "duration_str": single_dur_str,
                                "start_seconds": 0.0,
                                "end_seconds": single_dur,
                                "start_time_str": "00:00:00",
                                "end_time_str": single_dur_str,
                            }]
                            lesson_ops_log.append(
                                f"[{datetime.datetime.now().strftime('%H:%M:%S')}] File audio singolo rilevato: '{cur_audio_name}'"
                                + (f" (durata: {single_dur_str})" if single_dur_str else "")
                            )
                        else:
                            t_step = time.perf_counter()
                            status_box.write(f"🔗 Concatenazione di {len(source_paths)} parti audio...")
                            first_stem = Path(source_paths[0]).stem
                            temp_concat_dir = Path(tempfile.gettempdir()) / "trascrizioni_batch_concat"
                            temp_concat_dir.mkdir(parents=True, exist_ok=True)
                            out_concat = str(temp_concat_dir / f"{first_stem}_unificata_{idx}.mp3")
                            cur_audio_path, cur_parts = concatenate_audio_files(
                                source_paths,
                                output_path=out_concat,
                                output_format="mp3"
                            )
                            cur_audio_name = f"{first_stem}_lezione_unificata.mp3"
                            timings["Concatenazione audio"] = time.perf_counter() - t_step
                            status_box.write(f"⏱️ Concatenazione completata in {format_elapsed(timings['Concatenazione audio'])}")
                            lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Concatenazione PyAV completata in {format_elapsed(timings['Concatenazione audio'])}: {len(cur_parts)} parti unificate -> '{cur_audio_name}'")

                        # Contesto extra arricchito con dettagli parti
                        lesson_extra_context = extra_context_notes.strip() if extra_context_notes else ""
                        if cur_parts and len(cur_parts) > 1:
                            parts_desc = "Struttura delle parti concatenate di questa lezione: " + ", ".join([
                                f"Parte {p['part']} ('{p['name']}', da {p['start_time_str']} a {p['end_time_str']})"
                                for p in cur_parts
                            ])
                            lesson_extra_context = f"{lesson_extra_context} | {parts_desc}" if lesson_extra_context else parts_desc

                        cur_raw = ""
                        cur_srt = ""
                        cur_fluent = ""
                        cur_rielab = ""

                        # 2. Trascrizione Audio
                        if do_fluent or do_tts or do_rielaborato:
                            t_step = time.perf_counter()
                            status_box.write(f"🎙️ Trascrizione audio con {engine_choice}...")
                            lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Avvio trascrizione con {engine_choice}...")
                            if "Gemini Audio" in engine_choice:
                                cur_raw, cur_srt, _ = transcribe_gemini_audio(
                                    file_path=cur_audio_path,
                                    api_key=active_key,
                                    model_name=gemini_model,
                                    recording_type=effective_rec_type,
                                    extra_context=lesson_extra_context,
                                    overlap_sec=float(gemini_overlap_sec),
                                    progress_callback=lambda prog, msg: status_box.write(f"🎙️ {msg}"),
                                )
                            else:
                                cur_raw, cur_srt, _ = transcribe_whisper(
                                    file_path=cur_audio_path,
                                    model_size=whisper_model,
                                    progress_callback=lambda prog, msg: status_box.write(f"🎙️ {msg}"),
                                )
                            timings["Trascrizione audio (ASR)"] = time.perf_counter() - t_step
                            raw_w_count = len(cur_raw.split()) if cur_raw else 0
                            status_box.write(f"⏱️ Trascrizione audio completata in {format_elapsed(timings['Trascrizione audio (ASR)'])}")
                            lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Trascrizione audio completata in {format_elapsed(timings['Trascrizione audio (ASR)'])} ({raw_w_count} parole grezze)")

                            if do_fluent:
                                t_step = time.perf_counter()
                                status_box.write(f"✍️ Elaborazione Trascrizione Fluida con {gemini_model}...")
                                lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Avvio revisione fluida ed editoriale con {gemini_model}...")
                                cur_fluent = correct_transcription_fluent(
                                    text=cur_raw,
                                    api_key=active_key,
                                    model_name=gemini_model,
                                    recording_type=effective_rec_type,
                                    extra_context=lesson_extra_context,
                                    custom_rules=st.session_state.get("fluent_rules", DEFAULT_FLUENT_RULES),
                                    status_callback=lambda msg: status_box.write(msg),
                                )
                                timings["Trascrizione fluida"] = time.perf_counter() - t_step
                                fl_w_count = len(cur_fluent.split()) if cur_fluent else 0
                                status_box.write(f"⏱️ Trascrizione fluida completata in {format_elapsed(timings['Trascrizione fluida'])}")
                                lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Trascrizione fluida completata in {format_elapsed(timings['Trascrizione fluida'])} ({fl_w_count} parole)")

                        # 3. Generazione del Rielaborato
                        if do_rielaborato:
                            source_for_rielab = cur_fluent or cur_raw
                            if source_for_rielab:
                                t_step = time.perf_counter()
                                status_box.write(f"📑 Redazione Rielaborato (saggio critico organico) con {gemini_model}...")
                                active_preset_label = st.session_state.get("active_rielaborato_preset", "Default")
                                lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Avvio redazione Rielaborato con {gemini_model} (preset: '{active_preset_label}')...")
                                cur_rielab = generate_rielaborato(
                                    text=source_for_rielab,
                                    api_key=active_key,
                                    model_name=gemini_model,
                                    recording_type=effective_rec_type,
                                    extra_context=lesson_extra_context,
                                    creation_rules=st.session_state.get("rielaborato_rules", DEFAULT_RIELABORATO_RULES),
                                    status_callback=lambda msg: status_box.write(msg),
                                )
                                timings["Rielaborato"] = time.perf_counter() - t_step
                                rielab_w_count = len(cur_rielab.split()) if cur_rielab else 0
                                status_box.write(f"⏱️ Rielaborato completato in {format_elapsed(timings['Rielaborato'])}")
                                lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Rielaborato didattico completato in {format_elapsed(timings['Rielaborato'])} ({rielab_w_count} parole)")

                        # 3b. Generazione File Audio (Text to Speech) basato sulla trascrizione
                        cur_tts_path = None
                        if do_tts:
                            text_for_tts = cur_fluent or cur_raw
                            if text_for_tts:
                                t_step = time.perf_counter()
                                selected_voice_name = AVAILABLE_VOICES.get(tts_voice, tts_voice)
                                status_box.write(f"🔊 Generazione audio parlato (TTS) con voce {selected_voice_name}...")
                                lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Avvio sintesi vocale TTS (voce: '{tts_voice}', velocità: {tts_rate})...")
                                temp_tts_dir = Path(tempfile.gettempdir()) / "trascrizioni_tts"
                                temp_tts_dir.mkdir(parents=True, exist_ok=True)
                                temp_tts_file = str(temp_tts_dir / f"lesson_{idx}_tts.mp3")
                                try:
                                    cur_tts_path = generate_tts_audio(
                                        text=text_for_tts,
                                        output_path=temp_tts_file,
                                        voice=tts_voice,
                                        rate=tts_rate,
                                        progress_callback=lambda prog, msg: status_box.write(f"🔊 {msg}"),
                                    )
                                    timings["Audio parlato (TTS)"] = time.perf_counter() - t_step
                                    dur_tts_str = ""
                                    if cur_tts_path and Path(cur_tts_path).is_file():
                                        try:
                                            dur_tts_sec = get_media_duration(cur_tts_path)
                                            dur_tts_str = f" (durata: {format_seconds(dur_tts_sec)})"
                                        except Exception:
                                            pass
                                    status_box.write(f"⏱️ Sintesi vocale completata in {format_elapsed(timings['Audio parlato (TTS)'])}")
                                    lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Sintesi vocale completata in {format_elapsed(timings['Audio parlato (TTS)'])}{dur_tts_str}")
                                except Exception as e_tts:
                                    lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] ⚠️ Errore sintesi vocale: {e_tts}")
                                    status_box.write(f"⚠️ Avviso sintesi vocale non riuscita: {e_tts}")

                        # 4. Salvataggio sessione su disco in output/
                        t_save = time.perf_counter()
                        save_targets = ["trascrizioni", "log"]
                        if do_rielaborato and cur_rielab:
                            save_targets.insert(0, "rielaborati")
                        if cur_tts_path:
                            save_targets.append("audio TTS")
                        if do_zip:
                            save_targets.append("archivio ZIP con PDF")
                        lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Salvataggio sessione in {', '.join(save_targets)}...")
                        saved = save_transcription_session(
                            original_filename=cur_audio_name,
                            raw_text=cur_raw,
                            srt_text=cur_srt,
                            fluent_text=cur_fluent,
                            rielaborato_text=cur_rielab,
                            recording_type=effective_rec_type,
                            topic=lesson_topic,
                            audio_date=lesson_date,
                            audio_time=lesson_time,
                            audio_parts=cur_parts,
                            creation_rules=st.session_state.get("rielaborato_rules") if do_rielaborato else None,
                            operations_log=lesson_ops_log,
                            tts_audio_path=cur_tts_path,
                            create_zip=do_zip,
                        )

                        # 5. Spostamento file elaborati nella cartella 'audio elaborati'
                        moved = move_to_processed_audio(source_paths)
                        if moved:
                            status_box.write(f"📦 Archiviati {len(moved)} file in `{AUDIO_PROCESSED_DIR.name}`.")
                            lesson_ops_log.append(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Archiviati {len(moved)} file sorgente in '{AUDIO_PROCESSED_DIR.name}'")

                        timings["Salvataggio e archiviazione"] = time.perf_counter() - t_save
                        timings["Totale lezione"] = time.perf_counter() - lesson_t0

                        prefix = generate_base_prefix(
                            original_filename=cur_audio_name,
                            topic=lesson_topic,
                            audio_date=lesson_date,
                            audio_time=lesson_time,
                        )

                        batch_results.append({
                            "success": True,
                            "topic": lesson_topic,
                            "date": lesson_date,
                            "time": lesson_time,
                            "prefix": prefix,
                            "files": lesson_files,
                            "audio_path": cur_audio_path,
                            "audio_name": cur_audio_name,
                            "audio_parts": cur_parts,
                            "fluent_text": Path(saved["fluent_txt"]).read_text(encoding="utf-8") if ("fluent_txt" in saved and Path(saved["fluent_txt"]).is_file()) else cur_fluent,
                            "rielaborato_text": Path(saved["rielaborato_md"]).read_text(encoding="utf-8") if ("rielaborato_md" in saved and Path(saved["rielaborato_md"]).is_file()) else cur_rielab,
                            "raw_text": cur_raw,
                            "audio_tts_path": str(saved.get("audio_tts", "")) if "audio_tts" in saved else "",
                            "saved_paths": {k: str(v) for k, v in saved.items()},
                            "create_zip": do_zip,
                            "timings": timings,
                        })
                        status_box.update(label=f"✅ Lezione {idx}/{total_lessons} ({lesson_topic}) completata in {format_elapsed(timings['Totale lezione'])}!", state="complete")

                    except Exception as e:
                        status_box.update(label=f"❌ Errore nella Lezione {idx}/{total_lessons} ({lesson_topic}): {str(e)}", state="error")
                        status_box.exception(e)
                        batch_results.append({
                            "success": False,
                            "topic": lesson_topic,
                            "date": lesson_date,
                            "time": lesson_time,
                            "files": lesson_files,
                            "error": str(e),
                            "elapsed": time.perf_counter() - lesson_t0,
                        })
                        # I file NON vengono spostati se c'è stato un errore!

                prog_master.progress(idx / total_lessons)

            batch_elapsed = time.perf_counter() - batch_t0
            st.session_state.batch_results = batch_results
            st.session_state.batch_elapsed = batch_elapsed
            succ_count = sum(1 for r in batch_results if r.get("success"))
            status_master.markdown(f"### 🎉 Lotto terminato in **{format_elapsed(batch_elapsed)}**: **{succ_count} su {total_lessons}** lezioni elaborate con successo!")

            # Aggiorna lo stato globale con l'ultima lezione per retrocompatibilità
            if succ_count > 0:
                last_succ = [r for r in batch_results if r.get("success")][-1]
                st.session_state.fluent_text = last_succ.get("fluent_text", "")
                st.session_state.rielaborato_text = last_succ.get("rielaborato_text", "")
                st.session_state.breakdown_text = last_succ.get("rielaborato_text", "")
                st.session_state.raw_text = last_succ.get("raw_text", "")
                st.session_state.current_audio_name = last_succ.get("audio_name", "")
                st.session_state.audio_topic = last_succ.get("topic", "")
                st.session_state.audio_date = last_succ.get("date")
                st.session_state.audio_time = last_succ.get("time")
                st.session_state.saved_paths = last_succ.get("saved_paths", {})
                st.session_state.tts_audio_path = last_succ.get("audio_tts_path", "")
                st.session_state.audio_parts = last_succ.get("audio_parts", [])

            # Reset schede lezioni per rimuovere i file appena elaborati
            if audio_source_type == "Cartella locale 'audio' 📂":
                st.session_state.lesson_groups = [{
                    "id": 1,
                    "files": [],
                    "topic": "",
                    "specify_dt": True,
                    "date": datetime.date.today(),
                    "time": datetime.datetime.now().time().replace(second=0, microsecond=0),
                }]
                st.session_state.next_lesson_id = 2


# --- VISUALIZZAZIONE DEI RISULTATI (SINGOLI & CUMULATIVI) ---
if st.session_state.get("batch_results"):
    st.divider()
    all_res = st.session_state.batch_results
    successful_res = [r for r in all_res if r.get("success")]
    failed_res = [r for r in all_res if not r.get("success")]

    st.subheader("🎉 Risultati Elaborazione Lotto")

    col_m1, col_m2, col_m_time, col_m3 = st.columns([1.0, 0.9, 1.1, 2.3])
    with col_m1:
        st.metric("✅ Lezioni Riuscite", len(successful_res))
    with col_m2:
        st.metric("❌ Errori", len(failed_res))
    with col_m_time:
        batch_elapsed_val = st.session_state.get("batch_elapsed")
        if batch_elapsed_val is not None:
            st.metric("⏱️ Tempo Totale", format_elapsed(batch_elapsed_val))
    with col_m3:
        if successful_res and any(r.get("create_zip", "zip" in r.get("saved_paths", {})) for r in successful_res):
            batch_zip_bytes = create_batch_zip_archive_bytes(successful_res)
            batch_zip_filename = f"lotto_lezioni_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
            st.download_button(
                label="📦 Scarica Archivio Cumulativo del Lotto (.ZIP)",
                data=batch_zip_bytes,
                file_name=batch_zip_filename,
                mime="application/zip",
                type="primary",
                use_container_width=True,
                help=f"Scarica tutti i file generati ({len(successful_res)} lezioni) organizzati in sottocartelle."
            )

    if failed_res:
        with st.expander("⚠️ Dettaglio lezioni non completate", expanded=True):
            for fr in failed_res:
                st.error(f"Lezione: **{fr.get('topic') or 'Senza titolo'}** (File: `{', '.join(fr.get('files', []))}`) — Errore: {fr.get('error')}")

    if successful_res:
        st.markdown("#### 📖 Esplora Risultati per Lezione")

        lesson_names = [
            f"{i+1}. {r.get('topic') or r.get('prefix')} ({r.get('date').strftime('%d/%m/%Y') if r.get('date') else 'Senza data'})"
            for i, r in enumerate(successful_res)
        ]
        sel_idx = st.selectbox(
            "Seleziona la lezione da consultare:",
            options=range(len(successful_res)),
            format_func=lambda i: lesson_names[i],
            key="sb_selected_batch_lesson"
        )
        cur_lesson = successful_res[sel_idx]
        cur_prefix = cur_lesson.get("prefix") or "lezione"

        # Download ZIP singolo della lezione (se richiesto)
        saved_paths_cur = cur_lesson.get("saved_paths", {})
        has_single_zip = "zip" in saved_paths_cur or cur_lesson.get("create_zip", False)
        saved_dirs = []
        if "rielaborato_md" in saved_paths_cur:
            saved_dirs.append(f"`{RIELABORATI_DIR.name}/`")
        if "fluent_txt" in saved_paths_cur:
            saved_dirs.append(f"`{TRASCRIZIONI_DIR.name}/`")
        if "audio_tts" in saved_paths_cur:
            saved_dirs.append(f"`{AUDIO_TTS_DIR.name}/`")
        if "zip" in saved_paths_cur:
            saved_dirs.append(f"`{ZIP_DIR.name}/`")
        if "log_txt" in saved_paths_cur:
            saved_dirs.append(f"`{LOGS_DIR.name}/`")
        saved_dirs_str = " • ".join(saved_dirs) if saved_dirs else f"`{OUTPUT_DIR.name}/`"

        if has_single_zip:
            col_single_dl, col_single_info = st.columns([1.5, 2.5])
            with col_single_dl:
                single_paths = {k: Path(v) for k, v in saved_paths_cur.items() if Path(v).is_file()}
                if single_paths:
                    single_zip = create_zip_archive_bytes(single_paths)
                    st.download_button(
                        label=f"⬇️ Scarica ZIP Lezione ({cur_prefix}.zip)",
                        data=single_zip,
                        file_name=f"{cur_prefix}.zip",
                        mime="application/zip",
                        use_container_width=True,
                        key=f"btn_dl_single_zip_{sel_idx}"
                    )
            with col_single_info:
                st.caption(f"📁 Salvati in: {saved_dirs_str}")
        else:
            st.caption(f"📁 Salvati in: {saved_dirs_str}")

        # Tempistiche di elaborazione della lezione
        lesson_timings = cur_lesson.get("timings")
        if lesson_timings:
            tot_t = lesson_timings.get("Totale lezione")
            tot_label = f" — Totale: **{format_elapsed(tot_t)}**" if tot_t is not None else ""
            with st.container(border=True):
                st.markdown(f"⏱️ **Tempistiche di elaborazione**{tot_label}")
                step_items = [(k, v) for k, v in lesson_timings.items() if k != "Totale lezione"]
                if step_items:
                    t_cols = st.columns(len(step_items))
                    for col_t, (step_name, step_sec) in zip(t_cols, step_items):
                        with col_t:
                            col_t.metric(step_name, format_elapsed(step_sec))

        # Tabs Rielaborato, Trascrizione Fluida, Audio TTS e Log
        tab_rielab, tab_fluent, tab_tts, tab_log = st.tabs([
            "📑 Rielaborato",
            "✍️ Trascrizione Fluida",
            "🔊 Audio Trascrizione (TTS)",
            "📋 Registro Operazioni (log.txt)"
        ])

        with tab_rielab:
            r_file = cur_lesson.get("saved_paths", {}).get("rielaborato_md") or (RIELABORATI_DIR / f"{cur_prefix}_rielaborato.md")
            if r_file and Path(r_file).is_file():
                try:
                    r_text = Path(r_file).read_text(encoding="utf-8")
                except Exception:
                    r_text = cur_lesson.get("rielaborato_text") or ""
            else:
                r_text = cur_lesson.get("rielaborato_text") or ""

            if r_text:
                hints = [cur_lesson.get("topic"), cur_prefix, cur_lesson.get("audio_name")]
                _, _, a_dt_str, has_a_dt = parse_audio_date_time(
                    audio_date=cur_lesson.get("date"),
                    audio_time=cur_lesson.get("time"),
                    text_hints=hints,
                )
                now_exec = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
                a_dur_str = ""
                if cur_lesson.get("audio_parts"):
                    tot_s = sum(p.get("duration_seconds", 0.0) for p in cur_lesson.get("audio_parts"))
                    if tot_s > 0:
                        a_dur_str = format_seconds(tot_s)

                r_text = format_header_rielaborato(
                    rielaborato_text=r_text,
                    audio_date_str=a_dt_str,
                    has_audio_dt=has_a_dt,
                    proc_dt_str=now_exec,
                    source_text=cur_lesson.get("fluent_text") or cur_lesson.get("raw_text") or "",
                    original_filename=cur_lesson.get("audio_name"),
                    audio_duration_str=a_dur_str,
                )
                r_text = append_metrics_if_missing(
                    rielaborato_text=r_text,
                    source_text=cur_lesson.get("fluent_text") or cur_lesson.get("raw_text") or "",
                    original_filename=cur_lesson.get("audio_name"),
                    audio_duration_str=a_dur_str,
                    audio_parts=cur_lesson.get("audio_parts"),
                    audio_date_str=a_dt_str,
                    has_audio_dt=has_a_dt,
                    proc_dt_str=now_exec,
                )

                st.download_button(
                    label="📄 Scarica Rielaborato (.md)",
                    data=r_text,
                    file_name=f"{cur_prefix}_rielaborato.md",
                    mime="text/markdown",
                    key=f"dl_md_{sel_idx}",
                    use_container_width=True,
                )
                if "zip" in saved_paths_cur:
                    st.caption(f"💡 Il Rielaborato è salvato in `{RIELABORATI_DIR.name}/` (.md). Il PDF è consultabile all'interno del file ZIP in `{ZIP_DIR.name}/`.")
                else:
                    st.caption(f"💡 Il Rielaborato è salvato in `{RIELABORATI_DIR.name}/` (.md).")
                if cur_lesson.get("audio_parts") and len(cur_lesson.get("audio_parts")) > 1:
                    with st.expander(f"🧩 Composizione Lezione ({len(cur_lesson.get('audio_parts'))} parti unificate)", expanded=False):
                        st.markdown(
                            "| Parte | File Sorgente | Inizio | Fine | Durata |\n"
                            "| :---: | :--- | :---: | :---: | :---: |\n" +
                            "\n".join([f"| **{p['part']}** | `{p['name']}` | {p['start_time_str']} | {p['end_time_str']} | {p['duration_str']} |" for p in cur_lesson.get("audio_parts")])
                        )
                st.markdown(r_text, unsafe_allow_html=True)
            else:
                st.info("Nessun rielaborato generato per questa lezione.")

        with tab_fluent:
            fl_file = cur_lesson.get("saved_paths", {}).get("fluent_txt") or (TRASCRIZIONI_DIR / f"{cur_prefix}_fluida.txt")
            if fl_file and Path(fl_file).is_file():
                try:
                    fl_text = Path(fl_file).read_text(encoding="utf-8")
                except Exception:
                    fl_text = cur_lesson.get("fluent_text") or ""
            else:
                fl_text = cur_lesson.get("fluent_text") or ""

            if fl_text:
                hints = [cur_lesson.get("topic"), cur_prefix, cur_lesson.get("audio_name")]
                _, _, a_dt_str, has_a_dt = parse_audio_date_time(
                    audio_date=cur_lesson.get("date"),
                    audio_time=cur_lesson.get("time"),
                    text_hints=hints,
                )
                now_exec = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

                a_dur_str = ""
                if cur_lesson.get("audio_parts"):
                    tot_s = sum(p.get("duration_seconds", 0.0) for p in cur_lesson.get("audio_parts"))
                    if tot_s > 0:
                        a_dur_str = format_seconds(tot_s)

                fl_txt_text = format_fluent_txt(
                    fluent_text=fl_text,
                    title=cur_lesson.get("topic") or cur_prefix,
                    audio_date_str=a_dt_str,
                    has_audio_dt=has_a_dt,
                    proc_dt_str=now_exec,
                    audio_duration_str=a_dur_str,
                    original_filename=cur_lesson.get("audio_name"),
                    audio_parts=cur_lesson.get("audio_parts"),
                    raw_text=cur_lesson.get("raw_text"),
                )
                fl_md_text = format_fluent_md(
                    fluent_text=fl_text,
                    title=cur_lesson.get("topic") or cur_prefix,
                    audio_date_str=a_dt_str,
                    has_audio_dt=has_a_dt,
                    proc_dt_str=now_exec,
                    audio_duration_str=a_dur_str,
                    original_filename=cur_lesson.get("audio_name"),
                    audio_parts=cur_lesson.get("audio_parts"),
                    raw_text=cur_lesson.get("raw_text"),
                )
                col_f1, col_f2 = st.columns([1, 1])
                with col_f1:
                    st.download_button(
                        label="⬇️ Scarica TXT Fluido",
                        data=fl_txt_text,
                        file_name=f"{cur_prefix}_fluida.txt",
                        mime="text/plain",
                        key=f"dl_txt_{sel_idx}"
                    )
                with col_f2:
                    st.download_button(
                        label="⬇️ Scarica MD Fluido",
                        data=fl_md_text,
                        file_name=f"{cur_prefix}_fluida.md",
                        mime="text/markdown",
                        key=f"dl_fmd_{sel_idx}"
                    )
                st.caption(f"💡 La trascrizione fluida è salvata su disco in `{TRASCRIZIONI_DIR.name}/{cur_prefix}_fluida.txt`.")
                st.text_area("Testo Fluido ed Editoriale:", value=fl_txt_text, height=450, key=f"ta_fl_{sel_idx}")
            else:
                st.info("Nessuna trascrizione fluida generata per questa lezione.")

        with tab_tts:
            tts_candidate = cur_lesson.get("saved_paths", {}).get("audio_tts") or (AUDIO_TTS_DIR / f"{cur_prefix}_audio.mp3")
            tts_p = Path(tts_candidate) if tts_candidate else None

            if tts_p and tts_p.is_file():
                dur_tts_info = ""
                try:
                    dur_sec = get_media_duration(str(tts_p))
                    dur_tts_info = f" • Durata: **{format_seconds(dur_sec)}**"
                except Exception:
                    pass
                sz_mb = tts_p.stat().st_size / (1024 * 1024)

                st.markdown("#### 🔊 Audio Parlato della Trascrizione (Text-to-Speech)")
                st.caption(f"Dimensione: **{sz_mb:.1f} MB**{dur_tts_info} • File: `{tts_p.name}`")

                # Ascolto integrato nel browser
                with open(tts_p, "rb") as f_tts:
                    audio_bytes = f_tts.read()
                st.audio(audio_bytes, format="audio/mp3")

                st.download_button(
                    label=f"⬇️ Scarica File Audio MP3 ({tts_p.name})",
                    data=audio_bytes,
                    file_name=tts_p.name,
                    mime="audio/mpeg",
                    key=f"dl_tts_audio_{sel_idx}",
                    use_container_width=True,
                )
                if "zip" in saved_paths_cur:
                    st.caption(f"💡 Il file audio è archiviato in `{AUDIO_TTS_DIR.name}/{tts_p.name}` ed è incluso nello ZIP della lezione.")
                else:
                    st.caption(f"💡 Il file audio è archiviato in `{AUDIO_TTS_DIR.name}/{tts_p.name}`.")
            else:
                st.info("Nessun file audio generato per questa lezione.")
                # Possibilità di generare l'audio al volo se la trascrizione è disponibile
                source_for_ondemand = cur_lesson.get("fluent_text") or cur_lesson.get("raw_text")
                if not source_for_ondemand:
                    fl_cand = cur_lesson.get("saved_paths", {}).get("fluent_txt") or (TRASCRIZIONI_DIR / f"{cur_prefix}_fluida.txt")
                    if fl_cand and Path(fl_cand).is_file():
                        try:
                            source_for_ondemand = Path(fl_cand).read_text(encoding="utf-8")
                        except Exception:
                            pass

                if source_for_ondemand:
                    st.markdown("---")
                    st.markdown("##### 🎙️ Genera File Audio (Text-to-Speech) per questa lezione:")
                    col_ond_1, col_ond_2 = st.columns([2, 1])
                    with col_ond_1:
                        ondemand_voice = st.selectbox(
                            "Voce narrante per la sintesi:",
                            options=list(AVAILABLE_VOICES.keys()),
                            format_func=lambda k: AVAILABLE_VOICES[k],
                            index=0,
                            key=f"sb_ondemand_voice_{sel_idx}"
                        )
                    with col_ond_2:
                        st.write("")
                        st.write("")
                        gen_now_btn = st.button("🔊 Genera Audio Ora", key=f"btn_gen_ondemand_{sel_idx}", use_container_width=True)

                    if gen_now_btn:
                        with st.spinner("Generazione audio parlato con sintesi vocale in corso..."):
                            try:
                                dest_mp3 = AUDIO_TTS_DIR / f"{cur_prefix}_audio.mp3"
                                generate_tts_audio(
                                    text=source_for_ondemand,
                                    output_path=str(dest_mp3),
                                    voice=ondemand_voice,
                                    rate=tts_rate,
                                )
                                if "saved_paths" not in cur_lesson:
                                    cur_lesson["saved_paths"] = {}
                                cur_lesson["saved_paths"]["audio_tts"] = str(dest_mp3)
                                # Aggiunge anche allo zip se presente
                                zip_p = cur_lesson.get("saved_paths", {}).get("zip") or (ZIP_DIR / f"{cur_prefix}.zip")
                                if zip_p and Path(zip_p).is_file():
                                    try:
                                        import zipfile
                                        with zipfile.ZipFile(zip_p, "a") as zf:
                                            zf.write(dest_mp3, arcname=dest_mp3.name)
                                    except Exception:
                                        pass
                                st.success(f"File audio creato con successo: `{dest_mp3.name}`!")
                                st.rerun()
                            except Exception as ex_ond:
                                st.error(f"Errore durante la generazione dell'audio TTS: {ex_ond}")

        with tab_log:
            log_p = cur_lesson.get("saved_paths", {}).get("log_txt")
            log_text_content = ""
            if log_p and Path(log_p).is_file():
                log_text_content = Path(log_p).read_text(encoding="utf-8")
            elif (LOGS_DIR / f"{cur_prefix}_log.txt").is_file():
                log_text_content = (LOGS_DIR / f"{cur_prefix}_log.txt").read_text(encoding="utf-8")
            elif (OUTPUT_DIR / f"{cur_prefix}_log.txt").is_file():
                log_text_content = (OUTPUT_DIR / f"{cur_prefix}_log.txt").read_text(encoding="utf-8")

            if log_text_content:
                st.download_button(
                    label="📋 Scarica Registro Operazioni (log.txt)",
                    data=log_text_content,
                    file_name=f"{cur_prefix}_log.txt",
                    mime="text/plain",
                    key=f"dl_log_{sel_idx}",
                    use_container_width=True,
                )
                st.text_area("Cronologia e dettagli operazioni:", value=log_text_content, height=450, key=f"ta_log_{sel_idx}")
            else:
                st.info("Nessun registro log disponibile per questa lezione.")
