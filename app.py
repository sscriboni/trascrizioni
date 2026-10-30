import os
import re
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
    RIELABORATO_RULE_PRESETS,
)
from export_utils import (
    save_transcription_session,
    generate_base_prefix,
    generate_zip_name,
    create_zip_archive_bytes,
    OUTPUT_DIR,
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

st.set_page_config(
    page_title="Studio Trascrizioni & Analisi Gemini",
    page_icon="🎙️",
    layout="wide",
    initial_sidebar_state="expanded",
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
if "rielaborato_rules" not in st.session_state:
    st.session_state.rielaborato_rules = DEFAULT_RIELABORATO_RULES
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

# --- SIDEBAR: Configurazione ---
with st.sidebar:
    st.title("⚙️ Impostazioni")

    st.subheader("🔑 Google Gemini API")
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

    st.divider()

    st.subheader("🎙️ Motore di Trascrizione")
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

    st.subheader("🧠 Modello Gemini")
    gemini_model = st.selectbox(
        "Modello Gemini:",
        options=[
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
            "gemini-flash-latest",
            "gemini-pro-latest",
        ],
        index=0,
        help="gemini-flash-lite-latest è ultra-veloce e ha altissima disponibilità per evitare l'errore di sovraccarico temporaneo (503).",
    )

    st.divider()
    st.caption(f"📁 **Archivio locale:** `{OUTPUT_DIR.resolve()}`")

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
        "Carica file (Drag & Drop)",
        "Link Google Drive ☁️",
        "Seleziona da file già presenti nella cartella di progetto",
    ],
    horizontal=True,
)

audio_file_path = None
audio_file_name = None

workspace_dir = Path(__file__).parent
media_extensions = {".mp3", ".mp4", ".wav", ".m4a", ".ogg", ".aac", ".wma", ".flac", ".webm", ".mkv"}

# 1. ORIGINE: CARICA FILE (DRAG & DROP)
if audio_source_type == "Carica file (Drag & Drop)":
    uploaded_files = st.file_uploader(
        "Trascina qui uno o più file audio o video della lezione:",
        type=["mp3", "mp4", "wav", "m4a", "ogg", "aac", "webm", "flac"],
        accept_multiple_files=True,
        help="Puoi caricare un singolo file audio oppure selezionare più parti (es. parte 1, parte 2): verranno concatenate automaticamente in un'unica lezione.",
    )
    if uploaded_files:
        temp_dir = Path(tempfile.gettempdir()) / "trascrizioni_upload"
        temp_dir.mkdir(parents=True, exist_ok=True)

        if len(uploaded_files) == 1:
            uf = uploaded_files[0]
            audio_file_name = uf.name
            temp_path = temp_dir / uf.name
            temp_path.write_bytes(uf.getbuffer())
            audio_file_path = str(temp_path)
            st.session_state.audio_parts = []
        else:
            st.info(f"📚 **Rilevati {len(uploaded_files)} file audio per questa lezione.** Verranno uniti in sequenza.")

            # Ordina o lascia l'ordine di selezione
            col_sort, _ = st.columns([1.5, 2.5])
            with col_sort:
                sort_alpha = st.checkbox("Ordina file alfabeticamente per nome (es. Parte1, Parte2)", value=True)

            files_to_process = list(uploaded_files)
            if sort_alpha:
                files_to_process = sorted(files_to_process, key=lambda f: f.name)

            saved_paths = []
            for f in files_to_process:
                p = temp_dir / f.name
                p.write_bytes(f.getbuffer())
                saved_paths.append(str(p))

            cache_key = "upload_" + "_".join([Path(p).name for p in saved_paths])

            if (st.session_state.concat_cache_key != cache_key or
                not st.session_state.concatenated_audio_path or
                not Path(st.session_state.concatenated_audio_path).is_file()):
                with st.spinner(f"🔗 Concatenazione di {len(saved_paths)} parti audio in un'unica lezione in corso..."):
                    first_stem = Path(saved_paths[0]).stem
                    out_target = str(temp_dir / f"{first_stem}_lezione_completa.mp3")
                    concat_path, parts = concatenate_audio_files(
                        saved_paths,
                        output_path=out_target,
                        output_format="mp3"
                    )
                    st.session_state.concat_cache_key = cache_key
                    st.session_state.concatenated_audio_path = concat_path
                    st.session_state.audio_parts = parts

            audio_file_path = st.session_state.concatenated_audio_path
            first_stem = Path(saved_paths[0]).stem
            audio_file_name = f"{first_stem}_lezione_unificata.mp3"

# 2. ORIGINE: GOOGLE DRIVE
elif audio_source_type == "Link Google Drive ☁️":
    st.info(
        "💡 **Come usare Google Drive:** Incolla uno o più link di condivisione di Google Drive (uno per riga se la lezione è suddivisa in più file audio). "
        "Assicurati che su Drive i file siano impostati con **'Chiunque abbia il link può visualizzare'**."
    )
    col_gdrive_url, col_gdrive_act = st.columns([3, 1])
    with col_gdrive_url:
        gdrive_url_input = st.text_area(
            "Link Google Drive (inserisci uno o più link, uno per riga):",
            placeholder="es. https://drive.google.com/file/d/1A2B3C.../view?usp=sharing\nes. https://drive.google.com/file/d/4D5E6F.../view?usp=sharing",
            help="Incolla uno o più link di condivisione di file audio o video da Google Drive.",
            height=90,
        )
    with col_gdrive_act:
        st.write("")
        st.write("")
        download_gdrive_btn = st.button("📥 Importa da Drive", use_container_width=True)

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
        valid_items = [(p, n) for p, n in st.session_state.gdrive_downloaded_items if Path(p).is_file()]
        if len(valid_items) == 1:
            audio_file_path = valid_items[0][0]
            audio_file_name = valid_items[0][1]
            st.session_state.audio_parts = []
            st.caption(f"📁 File attivo da Google Drive: **{audio_file_name}**")
        elif len(valid_items) > 1:
            st.info(f"📚 **Rilevati {len(valid_items)} file scaricati da Google Drive per questa lezione.**")
            paths_to_concat = [p for p, _ in valid_items]
            cache_key = "gdrive_" + "_".join([Path(p).name for p in paths_to_concat])

            if (st.session_state.concat_cache_key != cache_key or
                not st.session_state.concatenated_audio_path or
                not Path(st.session_state.concatenated_audio_path).is_file()):
                with st.spinner(f"🔗 Concatenazione di {len(paths_to_concat)} file audio da Google Drive in corso..."):
                    first_stem = Path(paths_to_concat[0]).stem
                    temp_dir = Path(tempfile.gettempdir()) / "trascrizioni_gdrive"
                    out_target = str(temp_dir / f"{first_stem}_lezione_completa.mp3")
                    concat_path, parts = concatenate_audio_files(
                        paths_to_concat,
                        output_path=out_target,
                        output_format="mp3"
                    )
                    st.session_state.concat_cache_key = cache_key
                    st.session_state.concatenated_audio_path = concat_path
                    st.session_state.audio_parts = parts

            audio_file_path = st.session_state.concatenated_audio_path
            first_stem = Path(valid_items[0][1]).stem
            audio_file_name = f"{first_stem}_lezione_unificata.mp3"

# 3. ORIGINE: FILE LOCALI NELLA CARTELLA DI PROGETTO
else:
    available_files = [f.name for f in workspace_dir.iterdir() if f.suffix.lower() in media_extensions]
    if available_files:
        selected_files = st.multiselect(
            "Seleziona uno o più file audio per la lezione (in ordine di ascolto):",
            options=available_files,
            help="Seleziona un singolo file o più parti audio nell'ordine corretto per concatenarli in un'unica lezione."
        )
        if len(selected_files) == 1:
            audio_file_name = selected_files[0]
            audio_file_path = str(workspace_dir / selected_files[0])
            st.session_state.audio_parts = []
        elif len(selected_files) > 1:
            st.info(f"📚 **Selezionati {len(selected_files)} file dalla cartella per questa lezione.**")
            paths_to_concat = [str(workspace_dir / fn) for fn in selected_files]
            cache_key = "local_" + "_".join(selected_files)

            if (st.session_state.concat_cache_key != cache_key or
                not st.session_state.concatenated_audio_path or
                not Path(st.session_state.concatenated_audio_path).is_file()):
                with st.spinner(f"🔗 Concatenazione di {len(selected_files)} file audio in corso..."):
                    first_stem = Path(selected_files[0]).stem
                    temp_dir = Path(tempfile.gettempdir()) / "trascrizioni_local_concat"
                    temp_dir.mkdir(parents=True, exist_ok=True)
                    out_target = str(temp_dir / f"{first_stem}_lezione_completa.mp3")
                    concat_path, parts = concatenate_audio_files(
                        paths_to_concat,
                        output_path=out_target,
                        output_format="mp3"
                    )
                    st.session_state.concat_cache_key = cache_key
                    st.session_state.concatenated_audio_path = concat_path
                    st.session_state.audio_parts = parts

            audio_file_path = st.session_state.concatenated_audio_path
            first_stem = Path(selected_files[0]).stem
            audio_file_name = f"{first_stem}_lezione_unificata.mp3"
    else:
        st.info("Nessun file audio/video rilevato nella cartella del progetto.")

# Box Dettaglio Parti Concatenate (se multi-audio)
if st.session_state.audio_parts and len(st.session_state.audio_parts) > 1:
    with st.expander(f"🧩 **Composizione della Lezione ({len(st.session_state.audio_parts)} parti unificate)**", expanded=True):
        st.markdown(
            "| Parte | File Sorgente | Inizio | Fine | Durata |\n"
            "| :---: | :--- | :---: | :---: | :---: |\n" +
            "\n".join([f"| **{p['part']}** | `{p['name']}` | {p['start_time_str']} | {p['end_time_str']} | {p['duration_str']} |" for p in st.session_state.audio_parts])
        )
        total_sec = st.session_state.audio_parts[-1]["end_seconds"]
        st.caption(f"⏱️ **Durata complessiva della lezione unificata:** `{format_seconds(total_sec)}`")

# Player Audio & Download Audio Unificato
if audio_file_path and Path(audio_file_path).is_file():
    st.audio(audio_file_path)
    file_size_mb = Path(audio_file_path).stat().st_size / (1024 * 1024)

    col_play_info, col_play_dl = st.columns([2.5, 1.5])
    with col_play_info:
        if st.session_state.audio_parts and len(st.session_state.audio_parts) > 1:
            st.caption(f"🎧 **Audio Unificato della Lezione:** `{audio_file_name}` | Dimensione: **{file_size_mb:.1f} MB** ({len(st.session_state.audio_parts)} parti)")
        else:
            st.caption(f"📄 File: **{audio_file_name}** | Dimensione: **{file_size_mb:.1f} MB**")

    with col_play_dl:
        if st.session_state.audio_parts and len(st.session_state.audio_parts) > 1:
            with open(audio_file_path, "rb") as f_aud:
                st.download_button(
                    "⬇️ Scarica Audio Completo (.mp3)",
                    data=f_aud.read(),
                    file_name=audio_file_name,
                    mime="audio/mp3",
                    use_container_width=True,
                    help="Scarica il file audio unificato contenente tutte le parti concatenate della lezione."
                )

# Informazioni Audio per Nomenclatura e Archivio ZIP
st.subheader("🏷️ Informazioni Audio & Archivio (.ZIP)")
col_arg_input, col_dt_pick = st.columns([1.4, 1.6])

with col_arg_input:
    audio_topic_raw = st.text_input(
        "Argomento dell'audio (un vocabolo senza spazi):",
        value=st.session_state.get("audio_topic", ""),
        placeholder="es. Fisica, Riunione, Bilancio, Lezione5...",
        help="Tipicamente un solo vocabolo senza spazi. Se specificato insieme a data e ora, il file ZIP scaricabile si chiamerà <argomento>_<yyyymmdd>_<ora>.zip",
    )
    audio_topic_clean = re.sub(r'[^a-zA-Z0-9_\-]', '', audio_topic_raw.strip())
    if audio_topic_raw.strip() and audio_topic_clean != audio_topic_raw.strip():
        st.caption(f"ℹ️ Argomento formattato senza spazi: **`{audio_topic_clean}`**")

with col_dt_pick:
    specify_dt = st.checkbox(
        "📅 Specifica Data e Ora dell'audio",
        value=bool(st.session_state.get("audio_date")),
        help="Se selezionato, la data (nel formato yyyymmdd) e l'ora verranno concatenate all'argomento nel nome del file .zip",
    )
    if specify_dt:
        col_d, col_t = st.columns([1, 1])
        with col_d:
            audio_date_val = st.date_input("Data audio:", value=st.session_state.get("audio_date") or datetime.date.today())
        with col_t:
            audio_time_val = st.time_input("Ora audio:", value=st.session_state.get("audio_time") or datetime.datetime.now().time().replace(microsecond=0))
    else:
        audio_date_val = None
        audio_time_val = None

preview_zip = generate_zip_name(
    original_filename=audio_file_name or "audio",
    topic=audio_topic_clean,
    audio_date=audio_date_val,
    audio_time=audio_time_val,
)
if audio_topic_clean and audio_date_val:
    st.caption(f"📦 Nome file ZIP generato: **`{preview_zip}`** *(Argomento + Data yyyymmdd + Ora)*")
else:
    st.caption(f"📦 Nome file ZIP generato: **`{preview_zip}`** *(Nome predefinito da file audio)*")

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

with st.expander("📝 Regole di creazione del Rielaborato (parametro personalizzabile)", expanded=False):
    st.caption("Personalizza le direttive che Gemini applicherà per redigere il documento **Rielaborato** (stile, estensione, linguaggio, formattazione):")
    
    col_preset, col_apply = st.columns([3, 1.5])
    with col_preset:
        preset_choice = st.selectbox(
            "Carica un profilo di regole preconfigurato:",
            options=list(RIELABORATO_RULE_PRESETS.keys()),
            index=1 if "Informatica" in rec_type_choice else 0,
            key="preset_rules_selector"
        )
    with col_apply:
        st.write("")
        st.write("")
        if st.button("📥 Carica Profilo", use_container_width=True):
            st.session_state.rielaborato_rules = RIELABORATO_RULE_PRESETS[preset_choice]
            st.rerun()

    rules_input_val = st.text_area(
        "Regole di creazione applicate:",
        value=st.session_state.get("rielaborato_rules", DEFAULT_RIELABORATO_RULES),
        height=220,
        help="Modifica queste regole per personalizzare lo stile di scrittura, l'estensione percentuale, il registro linguistico o i vincoli di formattazione."
    )
    col_reset_r, _ = st.columns([2.2, 2.8])
    with col_reset_r:
        if st.button("🔄 Ripristina profilo Didattico predefinito"):
            st.session_state.rielaborato_rules = DEFAULT_RIELABORATO_RULES
            st.rerun()
    st.session_state.rielaborato_rules = rules_input_val

st.divider()

# Controlli di esecuzione
col_btn, col_chk1, col_chk2 = st.columns([1.8, 1.4, 1.4])

with col_btn:
    start_btn = st.button("🚀 Avvia Elaborazione", type="primary", use_container_width=True)

with col_chk1:
    do_fluent = st.checkbox(
        "1. Trascrizione Fluida",
        value=True,
        help="Trascrive l'audio ed elabora direttamente la trascrizione fluida ed editoriale (senza passaggi intermedi non necessari)."
    )
with col_chk2:
    do_rielaborato = st.checkbox(
        "2. Rielaborato",
        value=True,
        help="Genera l'elaborazione discorsiva e approfondita in prosa fluida mantenendo circa l'80% del volume originale per studenti delle superiori (senza elenchi puntati a catena, senza prima persona, senza oralità, con concetti chiave in grassetto)."
    )

# ESECUZIONE DELLA PIPELINE
if start_btn:
    if not audio_file_path:
        st.error("Seleziona o carica un file audio prima di avviare il processo.")
    else:
        active_key = api_key_input.strip()
        needs_gemini = ("Gemini Audio" in engine_choice and do_fluent) or do_fluent or do_rielaborato
        if needs_gemini and not active_key:
            st.error("È richiesta la Chiave API di Gemini per completare i passaggi selezionati. Inseriscila nella barra laterale.")
        else:
            st.session_state.current_audio_name = audio_file_name
            st.session_state.audio_topic = audio_topic_clean
            st.session_state.audio_date = audio_date_val
            st.session_state.audio_time = audio_time_val

            # Costruisci contesto integrato se la lezione è composta da più parti
            effective_extra_context = extra_context_notes.strip() if extra_context_notes else ""
            if st.session_state.audio_parts and len(st.session_state.audio_parts) > 1:
                parts_desc = "Struttura delle parti concatenate di questa lezione: " + ", ".join([
                    f"Parte {p['part']} ('{p['name']}', da {p['start_time_str']} a {p['end_time_str']})"
                    for p in st.session_state.audio_parts
                ])
                effective_extra_context = f"{effective_extra_context} | {parts_desc}" if effective_extra_context else parts_desc

            status_container = st.status("Elaborazione in corso...", expanded=True)
            prog_bar = st.progress(0.0)

            try:
                # 1. TRASCRIZIONE AUDIO & GENERAZIONE TRASCRIZIONE FLUIDA
                if do_fluent:
                    status_container.update(label=f"Fase 1/2: Trascrizione audio ({effective_rec_type})...", state="running")

                    def on_progress(p: float, msg: str):
                        prog_bar.progress(p * 0.4)
                        status_container.write(f"🎙️ {msg}")

                    if "Gemini Audio" in engine_choice:
                        raw_txt, srt_txt, _ = transcribe_gemini_audio(
                            file_path=audio_file_path,
                            api_key=active_key,
                            model_name=gemini_model,
                            recording_type=effective_rec_type,
                            extra_context=effective_extra_context,
                            progress_callback=on_progress,
                        )
                    else:
                        raw_txt, srt_txt, _ = transcribe_whisper(
                            file_path=audio_file_path,
                            model_size=whisper_model,
                            progress_callback=on_progress,
                        )

                    st.session_state.raw_text = raw_txt
                    st.session_state.srt_text = srt_txt
                    prog_bar.progress(0.40)
                    status_container.write("✅ Trascrizione audio acquisita!")

                    # Rielaborazione stilistica fluida diretta
                    status_container.update(label=f"Fase 1/2: Elaborazione Trascrizione Fluida ed Editoriale...", state="running")
                    status_container.write(f"📖 Rielaborazione stilistica scorrevole senza intercalari né anacoluti con {gemini_model}...")

                    fluent = correct_transcription_fluent(
                        text=raw_txt,
                        api_key=active_key,
                        model_name=gemini_model,
                        recording_type=effective_rec_type,
                        extra_context=effective_extra_context,
                        status_callback=lambda msg: status_container.write(msg),
                    )
                    st.session_state.fluent_text = fluent
                    prog_bar.progress(0.65)
                    status_container.write("✅ Trascrizione fluida completata con successo!")

                # 2. GENERAZIONE DEL RIELABORATO
                if do_rielaborato:
                    source_for_rielab = st.session_state.fluent_text or st.session_state.raw_text
                    if source_for_rielab:
                        status_container.update(label=f"Fase 2/2: Generazione del Rielaborato ({effective_rec_type})...", state="running")
                        status_container.write(f"📑 Redazione saggio critico organico e scomposizione concettuale per studenti con {gemini_model}...")
                        prog_bar.progress(0.75)

                        rielab_res = generate_rielaborato(
                            text=source_for_rielab,
                            api_key=active_key,
                            model_name=gemini_model,
                            recording_type=effective_rec_type,
                            extra_context=effective_extra_context,
                            creation_rules=st.session_state.get("rielaborato_rules", DEFAULT_RIELABORATO_RULES),
                            status_callback=lambda msg: status_container.write(msg),
                        )
                        st.session_state.rielaborato_text = rielab_res
                        st.session_state.breakdown_text = rielab_res
                        prog_bar.progress(0.95)
                        status_container.write("✅ Rielaborato generato con successo!")

                # Salvataggio sessione su disco
                saved = save_transcription_session(
                    original_filename=audio_file_name,
                    raw_text=st.session_state.raw_text,
                    srt_text=st.session_state.srt_text,
                    fluent_text=st.session_state.fluent_text,
                    rielaborato_text=st.session_state.get("rielaborato_text") or st.session_state.get("breakdown_text"),
                    recording_type=effective_rec_type,
                    topic=audio_topic_clean,
                    audio_date=audio_date_val,
                    audio_time=audio_time_val,
                    audio_parts=st.session_state.audio_parts,
                    creation_rules=st.session_state.get("rielaborato_rules"),
                )
                st.session_state.saved_paths = {k: str(v) for k, v in saved.items()}

                prog_bar.progress(1.0)
                status_container.update(label="🎉 Elaborazione completata e file salvati in archivio!", state="complete")

            except Exception as e:
                status_container.update(label=f"❌ Errore durante l'elaborazione: {str(e)}", state="error")
                st.exception(e)

# --- VISUALIZZAZIONE RISULTATI ---
if st.session_state.fluent_text or st.session_state.get("rielaborato_text") or st.session_state.get("breakdown_text"):
    st.divider()

    # Prefisso base comune per ZIP e singoli file
    current_prefix = generate_base_prefix(
        original_filename=st.session_state.current_audio_name or "audio",
        topic=st.session_state.get("audio_topic"),
        audio_date=st.session_state.get("audio_date"),
        audio_time=st.session_state.get("audio_time"),
    )
    current_zip_name = f"{current_prefix}.zip"

    # Box di Download Archivio Completo .ZIP
    if st.session_state.saved_paths:
        paths_dict = {k: Path(v) for k, v in st.session_state.saved_paths.items()}
        zip_bytes = create_zip_archive_bytes(paths_dict)

        st.subheader("📦 Download Risultati Completi (.ZIP)")
        col_zip_btn, col_zip_info = st.columns([1.8, 2.2])
        with col_zip_btn:
            st.download_button(
                label="⬇️ Scarica Archivio Completo (.ZIP)",
                data=zip_bytes,
                file_name=current_zip_name,
                mime="application/zip",
                type="primary",
                use_container_width=True,
                help=f"File: {current_zip_name} (contiene {current_prefix}_rielaborato.md, {current_prefix}_fluida.txt, {current_prefix}_fluida.md, {current_prefix}_report.md)",
            )
        with col_zip_info:
            st.info(f"📁 **Nome Archivio ZIP:** `{current_zip_name}`\n\nContiene i file elaborati: `{current_prefix}_rielaborato.md`, `{current_prefix}_fluida.txt`, `{current_prefix}_fluida.md`, `{current_prefix}_report.md`.")

    # Notifica cartella salvata
    if st.session_state.saved_paths:
        report_p = st.session_state.saved_paths.get("report_md")
        if report_p:
            parent_dir = Path(report_p).parent
            st.caption(f"📁 **Percorso su disco:** `{parent_dir}`")

    tab_rielaborato, tab_fluent = st.tabs([
        "Rielaborato",
        "Trascrizione Fluida",
    ])

    # Contesto per eventuale rigenerazione
    regen_context = extra_context_notes.strip() if extra_context_notes else ""
    if st.session_state.audio_parts and len(st.session_state.audio_parts) > 1:
        parts_d = "Struttura delle parti concatenate di questa lezione: " + ", ".join([
            f"Parte {p['part']} ('{p['name']}', da {p['start_time_str']} a {p['end_time_str']})"
            for p in st.session_state.audio_parts
        ])
        regen_context = f"{regen_context} | {parts_d}" if regen_context else parts_d

    # TAB 1: RIELABORATO
    with tab_rielaborato:
        rielab_text = st.session_state.get("rielaborato_text") or st.session_state.get("breakdown_text") or ""
        if rielab_text:
            with st.expander("⚙️ Visualizza o modifica le regole prima di rigenerare", expanded=False):
                col_tab_preset, col_tab_apply = st.columns([3, 1.5])
                with col_tab_preset:
                    tab_selected_preset = st.selectbox(
                        "Carica un profilo di regole:",
                        options=list(RIELABORATO_RULE_PRESETS.keys()),
                        index=1 if "Informatica" in effective_rec_type else 0,
                        key="tab_preset_rules_selector"
                    )
                with col_tab_apply:
                    st.write("")
                    st.write("")
                    if st.button("📥 Applica Profilo", key="btn_apply_tab_preset", use_container_width=True):
                        st.session_state.rielaborato_rules = RIELABORATO_RULE_PRESETS[tab_selected_preset]
                        if "tab_rules_editor" in st.session_state:
                            st.session_state.tab_rules_editor = RIELABORATO_RULE_PRESETS[tab_selected_preset]
                        st.rerun()

                tab_rules_val = st.text_area(
                    "Regole di creazione applicate:",
                    value=st.session_state.get("rielaborato_rules", DEFAULT_RIELABORATO_RULES),
                    key="tab_rules_editor",
                    height=180,
                    help="Puoi modificare le regole direttamente qui e premere 'Rigenera Rielaborato' per ottenere una nuova versione personalizzata."
                )
                if tab_rules_val != st.session_state.get("rielaborato_rules"):
                    st.session_state.rielaborato_rules = tab_rules_val

            col_b_act1, col_b_act2 = st.columns([1, 4])
            with col_b_act1:
                st.download_button(
                    label="⬇️ Scarica Rielaborato (.md)",
                    data=rielab_text,
                    file_name=f"{current_prefix}_rielaborato.md",
                    mime="text/markdown",
                    use_container_width=True,
                )
            with col_b_act2:
                if st.button("🔄 Rigenera Rielaborato"):
                    with st.spinner("Rigenerazione del rielaborato in corso con le regole configurate..."):
                        src = st.session_state.fluent_text or st.session_state.raw_text
                        st.session_state.rielaborato_text = generate_rielaborato(
                            text=src,
                            api_key=api_key_input.strip(),
                            model_name=gemini_model,
                            recording_type=effective_rec_type,
                            extra_context=regen_context,
                            creation_rules=st.session_state.get("rielaborato_rules", DEFAULT_RIELABORATO_RULES),
                        )
                        st.session_state.breakdown_text = st.session_state.rielaborato_text
                        st.rerun()

            if st.session_state.audio_parts and len(st.session_state.audio_parts) > 1:
                with st.expander("Riferimento Parti Audio della Lezione", expanded=False):
                    st.markdown(
                        "| Parte | File Sorgente | Inizio | Fine | Durata |\n"
                        "| :---: | :--- | :---: | :---: | :---: |\n" +
                        "\n".join([f"| **{p['part']}** | `{p['name']}` | {p['start_time_str']} | {p['end_time_str']} | {p['duration_str']} |" for p in st.session_state.audio_parts])
                    )

            st.markdown(rielab_text, unsafe_allow_html=True)
        else:
            st.info("Nessun rielaborato generato. Seleziona la casella corrispondente e avvia l'elaborazione.")

    # TAB 2: TRASCRIZIONE FLUIDA
    with tab_fluent:
        if st.session_state.fluent_text:
            col_fl_act1, col_fl_act2, col_fl_act3 = st.columns([1, 1, 3])
            with col_fl_act1:
                st.download_button(
                    label="⬇️ Scarica TXT Fluido",
                    data=st.session_state.fluent_text,
                    file_name=f"{current_prefix}_fluida.txt",
                    mime="text/plain",
                    use_container_width=True,
                )
            with col_fl_act2:
                st.download_button(
                    label="⬇️ Scarica MD Fluido",
                    data=f"# Trascrizione Fluida: {current_prefix}\n\n{st.session_state.fluent_text}",
                    file_name=f"{current_prefix}_fluida.md",
                    mime="text/markdown",
                    use_container_width=True,
                )
            with col_fl_act3:
                if st.button("🔄 Rigenera Trascrizione Fluida"):
                    with st.spinner("Rigenerazione versione fluida in corso..."):
                        src_fluent = st.session_state.raw_text or st.session_state.fluent_text
                        st.session_state.fluent_text = correct_transcription_fluent(
                            text=src_fluent,
                            api_key=api_key_input.strip(),
                            model_name=gemini_model,
                            recording_type=effective_rec_type,
                            extra_context=regen_context,
                        )
                        st.rerun()

            if st.session_state.audio_parts and len(st.session_state.audio_parts) > 1:
                with st.expander("Riferimento Parti Audio della Lezione", expanded=False):
                    st.markdown(
                        "| Parte | File Sorgente | Inizio | Fine | Durata |\n"
                        "| :---: | :--- | :---: | :---: | :---: |\n" +
                        "\n".join([f"| **{p['part']}** | `{p['name']}` | {p['start_time_str']} | {p['end_time_str']} | {p['duration_str']} |" for p in st.session_state.audio_parts])
                    )

            st.text_area("Testo Fluido ed Editoriale (scorrevole per la lettura):", value=st.session_state.fluent_text, height=450)
        else:
            st.info("Nessuna trascrizione fluida generata. Seleziona la casella corrispondente e avvia l'elaborazione.")
